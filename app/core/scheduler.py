import os
import json
import logging
from datetime import datetime
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from .config_parser import apply_env_overrides
from .triggers.openproject_poller import execute_openproject_poller

logger = logging.getLogger("AgentScheduler")
logger.setLevel(logging.INFO)

class AgentScheduler:
    def __init__(self, trigger_callback, update_callback=None):
        self.scheduler = AsyncIOScheduler()
        self.trigger_callback = trigger_callback
        self.update_callback = update_callback
        self.jobs = {}

    def start(self):
        logger.info("Starting Periodic Agent Scheduler...")
        self.load_all_agents()
        self.scheduler.start()
        logger.info("Periodic Agent Scheduler started successfully.")

    def stop(self):
        self.scheduler.shutdown()
        logger.info("Periodic Agent Scheduler stopped.")

    def load_all_agents(self):
        agents_dir = "agents"
        if not os.path.exists(agents_dir):
            return
            
        for agent_id in os.listdir(agents_dir):
            config_path = os.path.join(agents_dir, agent_id, "config.json")
            if os.path.exists(config_path):
                self._load_agent(agent_id, config_path)

    def _load_agent(self, agent_id: str, config_path: str):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                config = json.load(f)

            # Same override semantics as the HTTP path (load_agent_config),
            # so scheduled runs behave identically to HTTP-triggered runs.
            apply_env_overrides(config)

            logger.info(f"--- Loading Agent: [{agent_id}] ---")
            logger.info(f"Agent [{agent_id}] is ready to receive HTTP trigger requests at: POST /api/v1/agent/{agent_id}/trigger")
                
            triggers = config.get("triggers", [])
            periodic_trigger = next((t for t in triggers if t.get("type") == "PeriodicTrigger"), None)
            
            if periodic_trigger and periodic_trigger.get("enabled"):
                cron_expr = periodic_trigger.get("cron")
                payload = periodic_trigger.get("payload", "Periodic check triggered.")
                if cron_expr:
                    job = self.scheduler.add_job(
                        self._execute_periodic_job,
                        CronTrigger.from_crontab(cron_expr),
                        args=[agent_id, config, payload],
                        id=f"{agent_id}_periodic",
                        replace_existing=True
                    )
                    self.jobs[agent_id] = job
                    logger.info(f"Agent [{agent_id}] configured to listen periodically with cron: '{cron_expr}'")
            
            op_poller = next((t for t in triggers if t.get("type") == "OpenProjectPoller"), None)
            if op_poller and op_poller.get("enabled"):
                cron_expr = op_poller.get("cron", "*/1 * * * *")
                job = self.scheduler.add_job(
                    execute_openproject_poller,
                    CronTrigger.from_crontab(cron_expr),
                    args=[agent_id, config, op_poller.get("config", {}), self.trigger_callback, self.update_callback],
                    id=f"{agent_id}_op_poller",
                    replace_existing=True
                )
                self.jobs[f"{agent_id}_op"] = job
                logger.info(f"Agent [{agent_id}] configured with OpenProject Poller (cron: '{cron_expr}')")

        except Exception as e:
            logger.error(f"Failed to load periodic triggers for agent [{agent_id}]: {e}")

    async def _execute_periodic_job(self, agent_id: str, config: dict, payload: str):
        try:
            thread_id = self.trigger_callback(agent_id, config, payload)
            state_dir = os.path.join("agents", agent_id)
            os.makedirs(state_dir, exist_ok=True)
            
            state_path = os.path.join(state_dir, "periodic_state.json")
            state_data = {
                "last_run": datetime.utcnow().isoformat() + "Z",
                "last_thread_id": thread_id,
                "status": "triggered"
            }
            with open(state_path, "w", encoding="utf-8") as f:
                json.dump(state_data, f, indent=2)
            logger.info(f"Periodic job triggered for {agent_id}, thread: {thread_id}")
        except Exception as e:
            logger.error(f"Error executing periodic job for {agent_id}: {e}", exc_info=True)
