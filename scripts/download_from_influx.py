#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Created on Wed May 20 17:56:52 2026

@author: martafalossi
"""

import pandas as pd
import xarray as xr
import numpy as np


token="4_vx7zx6ehMyrP_Vu9y8VKbvklzUN1u0b01AarVUWDgwrjNeBd0yVj6Iv0-NxvYFOvh54S4UoEzxkX5hCtlTLw=="


import influxdb_client, os, time
from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS

token = token
org = "marine"
url = "https://halos-mare.local:4431"

client = influxdb_client.InfluxDBClient(url=url, token=token,
                                              org=org, verify_ssl=False)


# download all data

print('start query')
 
query_api = client.query_api()

# ALL VARIABLES
# FIRST TWO WEEKS

query = """from(bucket: "marine")
 |> range(start: 2026-05-16T00:00:00Z, stop: 2026-05-23T00:00:00Z)"""
 #|> filter(fn: (r) => r._measurement == "measurement1")"""
 # set no filter so download all data
tables = query_api.query(query, org="marine")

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

#csv_path = '/Users/martafalossi/Downloads/20_0_5_ONLYINTEREST.csv'
parquet_path = '/Users/martafalossi/Downloads/1_weeks_ALL_VARIABLES.parquet'

# Save CSV
#df.to_csv(csv_path, index=False)

# Save Parquet
df.to_parquet(parquet_path, index=False)

#print(f'CSV saved: {csv_path}')
print(f'Parquet saved: {parquet_path}')
