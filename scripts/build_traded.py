import _bootstrap
from acrt.config import Settings
from acrt.pipeline import DataPipeline
from acrt.traded import TradedPanel

if __name__ == "__main__":
    DataPipeline().setup_logging("traded_panel")
    TradedPanel(Settings()).build()
