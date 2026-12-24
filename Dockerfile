# One image for the Python services: the prediction API and the Streamlit app.
# The command picks which one runs (see docker-compose.yml and render.yaml).
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv/retainiq

# Dependencies first: this layer is cached until requirements change.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-deps -e .

COPY sql ./sql
COPY data ./data
COPY reports ./reports
COPY app ./app
COPY .streamlit ./.streamlit

# Run as a non-root user.
RUN useradd --create-home retainiq && chown -R retainiq /srv/retainiq
USER retainiq

EXPOSE 8000 8501
# RETAINIQ_SERVICE picks the program: "app" runs Streamlit, anything else runs the API.
# Render sets ${PORT}; locally the API uses 8000 and the app 8501. Choosing by environment
# variable instead of a command override avoids hosts that split commands on spaces.
CMD ["sh", "-c", "python -m retainiq.bootstrap && if [ \"$RETAINIQ_SERVICE\" = app ]; then exec streamlit run app/streamlit_app.py --server.port ${PORT:-8501} --server.address 0.0.0.0; else exec uvicorn retainiq.api:app --host 0.0.0.0 --port ${PORT:-8000}; fi"]
