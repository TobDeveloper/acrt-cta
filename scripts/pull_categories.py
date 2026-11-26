import _bootstrap  # noqa: F401
from acrt.pipeline import DataPipeline

if __name__ == "__main__":
    pipe = DataPipeline()
    pipe.setup_logging("01b_categories")
    pipe.pull_categories()
