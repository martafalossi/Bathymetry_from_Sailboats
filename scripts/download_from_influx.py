#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Created on Wed May 20 17:56:52 2026

@author: martafalossi
"""

import pandas as pd
import xarray as xr
import numpy as np


token="yourtoken"


import influxdb_client, os, time
from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS

token = token
org = "bucket_name"
url = "halpi_directory"

client = influxdb_client.InfluxDBClient(url=url, token=token,
                                              org=org, verify_ssl=False)


# download all data

print('start query')
 
query_api = client.query_api()

# ALL VARIABLES
# time range
start_date=2026-05-16T00:00:00Z
end_date=2026-05-23T00:00:00Z
query = """from(bucket: "your_bucket")
 |> range(start: start_date , stop: end_date)"""
 #|> filter(fn: (r) => r._measurement == "yor_measurement")"""
 # set no filter so download all data
tables = query_api.query(query, org="your_bucket")

for table in tables:
  for record in table.records:
    print(record)


#from query sqlto pandas
rows = []

print('create pandas dataframe')


for table in tables:
    for record in table.records:

        rows.append({
            "time": record.get_time(),
            "value": record.get_value(),
            "field": record.get_field(),
            "measurement": record.get_measurement()
        })

df = pd.DataFrame(rows)

print(len(df))
print(df.measurement.unique())

#csv_path = 'your_savepath'
parquet_path = 'your_savepath'

# Save CSV
#df.to_csv(csv_path, index=False)

# Save Parquet
df.to_parquet(parquet_path, index=False)

#print(f'CSV saved: {csv_path}')
print(f'Parquet saved: {parquet_path}')
