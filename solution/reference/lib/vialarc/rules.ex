defmodule Vialarc.Rules do
  @moduledoc "Critical-value rule lookup. A manual flag never creates criticality."

  alias Vialarc.{DB, Util}

  def match(tx, test_code, scope, unit, value_text) do
    case DB.one(
           tx,
           "SELECT low::text, high::text, ack_timeout_sec, escalate_to FROM critical_rules WHERE test_code = $1 AND scope = $2 AND unit = $3",
           [test_code, scope, unit]
         ) do
      nil ->
        nil

      [low, high, timeout, escalate_to] ->
        v = Util.to_f(value_text)
        lo = if low, do: Util.to_f(low), else: nil
        hi = if high, do: Util.to_f(high), else: nil
        critical = (lo != nil and v < lo) or (hi != nil and v > hi)

        if critical do
          %{timeout: timeout, escalate_to: escalate_to}
        else
          nil
        end
    end
  end
end
