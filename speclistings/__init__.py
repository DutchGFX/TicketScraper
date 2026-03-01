import logging

import pandas as pd

pd.set_option("display.width", 10000, "display.max_columns", 1000)
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)-8s %(name)s  %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
)
