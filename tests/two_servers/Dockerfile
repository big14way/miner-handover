FROM python:3.12-slim
RUN apt-get update -qq && apt-get install -y -qq git >/dev/null && pip install -q uv
# The official example miner, on the v10 SDK. v10 renamed bt.axon to bt.Axon and so on; the miner is otherwise untouched.
RUN uv venv -q /old && uv pip install -q -p /old/bin/python "bittensor==10.5.0"
RUN git clone -q --depth 1 https://github.com/opentensor/bittensor-subnet-template /template \
 && find /template -name '*.py' | xargs perl -pi -e 's/\bbt\.(axon|subtensor|metagraph|wallet|config|dendrite)\b/"bt.".ucfirst($1)/ge'
COPY pyproject.toml README.md /src/
COPY handover /src/handover
RUN uv venv -q /tool && uv pip install -q -p /tool/bin/python /src
COPY tests/two_servers /e2e
WORKDIR /e2e
