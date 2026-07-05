#!/bin/bash
docker build -t karapazar/dynamic-agents:latest ./app
docker push karapazar/dynamic-agents:latest
