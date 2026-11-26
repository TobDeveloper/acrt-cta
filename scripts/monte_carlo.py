import _bootstrap  # noqa: F401
from acrt.pipeline import DataPipeline
from acrt.strategy.run import BacktestRunner

if __name__ == "__main__":
    DataPipeline().setup_logging("08_monte_carlo")
    BacktestRunner().monte_carlo()
