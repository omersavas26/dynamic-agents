import os

def parse_env_value(val: str):
    if val.lower() == "true": return True
    if val.lower() == "false": return False
    try:
        return int(val)
    except ValueError:
        pass
    try:
        return float(val)
    except ValueError:
        pass
    return val

def apply_env_overrides(config: dict):
    """
    Applies environment variables to the config dictionary using .NET Core style `__` separator.
    E.g. llm__model_name=gpt-3.5-turbo will override config["llm"]["model_name"].
    Lists are supported using indexes: triggers__0__enabled=false
    """
    for key, value in os.environ.items():
        if "__" not in key:
            continue
            
        parts = key.split("__")
        current = config
        
        valid = True
        for i, part in enumerate(parts[:-1]):
            if isinstance(current, list):
                if part.isdigit():
                    idx = int(part)
                    if idx < len(current):
                        current = current[idx]
                    else:
                        valid = False
                        break
                else:
                    valid = False
                    break
            elif isinstance(current, dict):
                if part not in current:
                    current[part] = {}
                current = current[part]
            else:
                valid = False
                break
                
        if valid:
            last_part = parts[-1]
            if isinstance(current, list) and last_part.isdigit():
                idx = int(last_part)
                if idx < len(current):
                    current[idx] = parse_env_value(value)
            elif isinstance(current, dict):
                current[last_part] = parse_env_value(value)
