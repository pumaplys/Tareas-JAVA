#!/usr/bin/env python3
"""Inventario de solo lectura. No muestra el token ni envia archivos."""
import json
from viralgen.publish.buffer_route import gql, CHANNELS

orgs=gql("query {account {organizations {id}}}",{})["account"]["organizations"]
for org in orgs:
    rows=gql(CHANNELS,{"input":{"organizationId":org["id"]}})["channels"]
    print(json.dumps({"organization":org["id"],"channels":[c for c in rows if c["service"] in ("instagram","tiktok")]},ensure_ascii=False))
