defmodule Vialarc.CLI do
  @moduledoc "JSON command entrypoint. Reads one {cmd, args} object on stdin."

  alias Vialarc.Error

  def main(args) do
    Application.ensure_all_started(:vialarc)

    if args == ["run"] do
      {code, payload} =
        case read_input() do
          {:ok, cmd, a} -> dispatch(cmd, a)
          :error -> {64, %{ok: false, error: "bad_request", detail: "stdin must be JSON {cmd, args}"}}
        end

      IO.puts(Jason.encode!(payload))
      System.halt(code)
    else
      IO.puts("usage: vialarc run < request.json")
      System.halt(64)
    end
  end

  defp read_input do
    case IO.read(:stdio, :eof) do
      data when is_binary(data) ->
        case Jason.decode(data) do
          {:ok, %{"cmd" => cmd} = req} -> {:ok, cmd, Map.get(req, "args", %{})}
          _ -> :error
        end

      _ ->
        :error
    end
  end

  def dispatch(cmd, args) when is_binary(cmd) and is_map(args) do
    try do
      data = Vialarc.Commands.run(cmd, args)
      {0, %{ok: true, data: data}}
    rescue
      e in Error -> {2, %{ok: false, error: e.code, detail: e.detail}}
      e in Postgrex.Error -> {3, %{ok: false, error: "db_error", detail: Exception.message(e)}}
      e -> {3, %{ok: false, error: "internal", detail: Exception.message(e)}}
    end
  end

  def dispatch(_cmd, _args), do: {64, %{ok: false, error: "bad_request", detail: "cmd must be a string"}}
end
