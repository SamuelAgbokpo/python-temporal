#!/bin/bash
cd /home/ubuntu/platform-temporal
source venv/bin/activate
#/home/ubuntu/platform-temporal/venv/bin/python3 start_workflow.py
/home/ubuntu/platform-temporal/venv/bin/python3 worker.py 
#& exit 0
