import _bootstrap
from acrt.pipeline import DataPipeline
from acrt.report.builder import ReportBuilder

if __name__ == "__main__":
    DataPipeline().setup_logging("report")
    print(ReportBuilder().build())
