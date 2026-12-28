defmodule Vialarc.DB do
  @moduledoc "PostgreSQL connection and transaction helpers."

  def config do
    [
      hostname: System.get_env("PGHOST", "pg"),
      port: String.to_integer(System.get_env("PGPORT", "5432")),
      database: System.get_env("PGDATABASE", "vialarc"),
      username: System.get_env("PGUSER", "vialarc"),
      password: System.get_env("PGPASSWORD", ""),
      pool_size: 1,
      backoff_type: :stop,
      max_restarts: 0,
      show_sensitive_data_on_connection_error: false
    ]
  end

  def open do
    {:ok, conn} = Postgrex.start_link(config())
    conn
  end

  def tx(fun) do
    conn = open()

    try do
      Postgrex.transaction(conn, fn tx -> fun.(tx) end)
    after
      try do
        GenServer.stop(conn, :normal, 5000)
      catch
        :exit, _ -> :ok
      end
    end
  end

  def q(tx, sql, params \\ []) do
    Postgrex.query!(tx, sql, params)
  end

  def one(tx, sql, params \\ []) do
    q(tx, sql, params).rows |> List.first()
  end
end
