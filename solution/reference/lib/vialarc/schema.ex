defmodule Vialarc.Schema do
  @moduledoc "Applies the published schema and seed. Idempotent."

  alias Vialarc.{DB, Error}

  @schema File.read!(Path.expand("../../priv/schema.sql", __DIR__))
  @seed File.read!(Path.expand("../../priv/seed.sql", __DIR__))

  def migrate do
    run_sql(@schema)
    run_sql(@seed)
    %{migrated: true}
  end

  defp run_sql(sql) do
    statements =
      sql
      |> String.split("-- @@", trim: true)
      |> Enum.map(&String.trim/1)
      |> Enum.reject(&(&1 == ""))

    case DB.tx(fn tx ->
           Enum.each(statements, fn statement -> DB.q(tx, statement) end)
           :ok
         end) do
      {:ok, :ok} -> :ok
      {:error, reason} -> Error.fail!("migration_failed", inspect(reason))
    end
  end
end
