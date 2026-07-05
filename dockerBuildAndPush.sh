#!/bin/bash
docker build -t karapazar/dynamic-agents ./app
docker push karapazar/dynamic-agents
