import os
import json
from datetime import datetime
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

class AgentScheduler:
    def __init__(self, trigger_callback):
        self.scheduler = AsyncIOScheduler()
        self.trigger_callback = trigger_callback
        self.jobs = {}

    def start(self):
        self.load_all_agents()
        self.scheduler.start()
        print("Periodic Agent Scheduler started.")

    def stop(self):
        self.scheduler.shutdown()
        print("Periodic Agent Scheduler stopped.")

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
                    print(f"Scheduled periodic trigger for agent {agent_id} with cron: {cron_expr}")
        except Exception as e:
            print(f"Failed to load periodic triggers for {agent_id}: {e}")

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
            print(f"Periodic job triggered for {agent_id}, thread: {thread_id}")
        except Exception as e:
            print(f"Error executing periodic job for {agent_id}: {e}")
