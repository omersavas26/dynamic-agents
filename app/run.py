import json
import logging
import uvicorn
import os

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")

if __name__ == "__main__":
    port = 8000
    ssl_keyfile = None
    ssl_certfile = None
    reload_enabled = False
    
    config_path = "global_config.json"
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            config = json.load(f)
            server_config = config.get("http_server", {})
            port = server_config.get("port", 8000)
            reload_enabled = server_config.get("reload", False)
            if server_config.get("https_enabled"):
                ssl_keyfile = server_config.get("ssl_keyfile")
                ssl_certfile = server_config.get("ssl_certfile")
                
    print(f"Starting Enterprise Agent Framework HTTP Server on port {port}...")
    if ssl_keyfile and ssl_certfile:
        print("HTTPS is ENABLED.")
        
    uvicorn.run(
        "core.api.main:app", 
        host="0.0.0.0", 
        port=port, 
        ssl_keyfile=ssl_keyfile, 
        ssl_certfile=ssl_certfile,
        reload=reload_enabled
    )
