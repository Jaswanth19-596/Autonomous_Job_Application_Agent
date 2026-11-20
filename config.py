import yaml

with open("config.yaml") as f:
    config = yaml.safe_load(f)

filters = config["jobright"]["filters"]
search_url = config["jobright"]["search_url"]



