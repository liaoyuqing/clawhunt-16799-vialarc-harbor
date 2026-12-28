FROM elixir:1.17.3@sha256:230d6d952c8fbae32161c5306f1bb4b20114ead71a2eefef48d27c14665c653a

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates python3 python3-psycopg2 postgresql-client default-mysql-client \
 && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 1000 --shell /bin/bash forge \
 && mkdir -p /opt/vialarc/deps /opt/vialarc/_build /opt/mix /opt/hex /app \
 && chown -R forge:forge /opt/vialarc /opt/mix /opt/hex /app

ENV MIX_ENV=prod \
    MIX_HOME=/opt/mix \
    HEX_HOME=/opt/hex \
    MIX_DEPS_PATH=/opt/vialarc/deps \
    MIX_BUILD_ROOT=/opt/vialarc/_build

WORKDIR /app
COPY --chown=forge:forge app/mix.exs app/mix.lock /app/
USER forge

RUN mix local.hex --force \
 && mix local.rebar --force \
 && mix deps.get \
 && mix deps.compile

ENV HEX_OFFLINE=1

COPY --chown=forge:forge app/ /app/

RUN mix compile \
 && mix escript.build

CMD ["sleep", "infinity"]
