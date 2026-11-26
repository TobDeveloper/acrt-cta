import _bootstrap  # noqa: F401
from acrt.pipeline import DataPipeline

if __name__ == "__main__":
    pipe = DataPipeline()
    pipe.setup_logging("06_costs")
    pipe.build_costs()
