defmodule Vialarc.Error do
  @moduledoc "A domain rejection: the command was understood but refused."

  defexception [:code, :detail]

  def exception(opts) do
    %__MODULE__{code: opts[:code] || "error", detail: opts[:detail] || ""}
  end

  def fail!(code, detail \\ "") do
    raise __MODULE__, code: code, detail: detail
  end

  @impl true
  def message(%{code: code, detail: detail}), do: to_string(code) <> ": " <> to_string(detail)
end
