from pathlib import Path
import tomllib

BASE_PATH = Path(__file__).resolve().parent.parent.parent
DEFAULT_CONFIG = {}


class ConfigParser:
    def __init__(self):
        self.config_path: Path = BASE_PATH / "config.toml"
        self.models: dict

        self.parse()

    def parse(self):
        with open(self.config_path, "rb") as file:
            config = tomllib.load(file)
            self.models = config["user_model_config"]

    def get_models(self):
        return self.models

if __name__ == "__main__":
    pars = ConfigParser()
    print(pars.models)
