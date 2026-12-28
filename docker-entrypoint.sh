#!/bin/bash

# pynnotator (and some libs) invoke bare `python`; the base image only ships python3
ln -sf /usr/bin/python3 /usr/local/bin/python

service rabbitmq-server start
sleep 5
pwd
pip3 install -q -e /pynnotator/

export USE_DOCKER=yes
#cp rockbio/local_settings.docker.py rockbio/local_settings.py

# Collect static files
echo "Collect static files"
python3 manage.py collectstatic --noinput

# Apply database migrations
echo "Apply database migrations"
python3 manage.py migrate

#hack to load the genes and diseases only once
if [ ! -f data/omim/loaded.txt ]; then
    python3 manage.py populate
    touch data/omim/loaded.txt
fi


export C_FORCE_ROOT='true'
# Start server
# echo "Starting annotator"
python3 manage.py celery &
# celery -A rockbio beat &
# celery -A rockbio worker -l debug -c 4 &

# Start server
echo "Starting server"
# --worker-tmp-dir /dev/shm: the worker heartbeat file lives in RAM, so slow disk I/O on the
# host cannot make gunicorn kill a healthy worker (WORKER TIMEOUT with no slow request).
gunicorn mendelmd.wsgi:application --bind 0.0.0.0:8000 --workers 3 --timeout 120 --worker-tmp-dir /dev/shm