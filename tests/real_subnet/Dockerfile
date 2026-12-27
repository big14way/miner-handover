# Synth (subnet 50), pinned. Its code and its dependency lock are used as published.
FROM handover-e2e
RUN git clone -q https://github.com/mode-network/synth-subnet /synth && cd /synth && git checkout -q 769abfd \
 && UV_PROJECT_ENVIRONMENT=/synthenv uv sync -q --frozen --no-dev --no-install-project
COPY tests/real_subnet /real
WORKDIR /real
