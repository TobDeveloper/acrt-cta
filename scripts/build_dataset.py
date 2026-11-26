import _bootstrap  # noqa: F401
from acrt.pipeline import DataPipeline

if __name__ == "__main__":
    pipe = DataPipeline()
    pipe.setup_logging("04_build")
    pipe.build()
