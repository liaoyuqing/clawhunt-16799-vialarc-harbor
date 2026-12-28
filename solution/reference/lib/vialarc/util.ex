defmodule Vialarc.Util do
  @moduledoc "Shared domain helpers: staff checks, order locking, barcodes, hashing."

  alias Vialarc.{DB, Error}

  def require!(true, _code, _detail), do: :ok
  def require!(false, code, detail), do: Error.fail!(code, detail)

  def tx!(fun) do
    case DB.tx(fun) do
      {:ok, value} -> value
      {:error, reason} -> Error.fail!("transaction_failed", inspect(reason))
    end
  end

  def staff!(tx, id, roles \\ nil) do
    case DB.one(tx, "SELECT id, role, active FROM staff WHERE id = $1", [id]) do
      nil ->
        Error.fail!("unknown_actor", "unknown staff: " <> to_string(id))

      [_id, _role, false] ->
        Error.fail!("inactive_actor", "inactive staff: " <> to_string(id))

      [sid, role, true] ->
        if roles != nil and role not in roles do
          Error.fail!("unauthorized_actor", "#{sid} role #{role} is not allowed")
        end

        %{id: sid, role: role}
    end
  end

  def order!(tx, order_no, lock \\ true) do
    sql =
      if lock do
        "SELECT id, order_no, patient_ref, patient_scope, ordered_by, current_version FROM orders WHERE order_no = $1 FOR UPDATE"
      else
        "SELECT id, order_no, patient_ref, patient_scope, ordered_by, current_version FROM orders WHERE order_no = $1"
      end

    case DB.one(tx, sql, [order_no]) do
      nil ->
        Error.fail!("unknown_order", "unknown order: " <> to_string(order_no))

      [id, no, ref, scope, by, ver] ->
        %{id: id, order_no: no, patient_ref: ref, patient_scope: scope, ordered_by: by, current_version: ver}
    end
  end

  def order_by_id!(tx, id, lock \\ true) do
    sql =
      if lock do
        "SELECT id, order_no, patient_ref, patient_scope, ordered_by, current_version FROM orders WHERE id = $1 FOR UPDATE"
      else
        "SELECT id, order_no, patient_ref, patient_scope, ordered_by, current_version FROM orders WHERE id = $1"
      end

    case DB.one(tx, sql, [id]) do
      nil ->
        Error.fail!("unknown_order", "unknown order id: " <> to_string(id))

      [oid, no, ref, scope, by, ver] ->
        %{id: oid, order_no: no, patient_ref: ref, patient_scope: scope, ordered_by: by, current_version: ver}
    end
  end

  def tests!(tx, order_id, version) do
    case DB.one(tx, "SELECT tests FROM order_versions WHERE order_id = $1 AND version = $2", [order_id, version]) do
      nil -> Error.fail!("unknown_version", "no such order version")
      [tests] -> tests
    end
  end

  def test_entry!(tests, code) do
    case Enum.find(tests, fn t -> t["code"] == code end) do
      nil -> Error.fail!("unknown_test", "test #{code} is not part of this order version")
      entry -> entry
    end
  end

  def read_only!(tx) do
    case DB.one(tx, "SELECT new_read_only FROM cutover_state WHERE id = 1") do
      [true] -> Error.fail!("new_read_only", "new system is read-only after rollback")
      _ -> :ok
    end
  end

  def normalize_value(v) when is_binary(v), do: String.trim(v)
  def normalize_value(v) when is_integer(v), do: Integer.to_string(v)
  def normalize_value(v) when is_float(v), do: :erlang.float_to_binary(v, [:short])
  def normalize_value(_), do: Error.fail!("bad_value", "value must be a number")

  def valid_number?(s), do: Regex.match?(~r/^-?[0-9]+(\.[0-9]+)?$/, s)

  def numstr(v) do
    s = normalize_value(v)
    require!(valid_number?(s), "bad_value", "not a numeric value: " <> inspect(s))
    s
  end

  def to_f(s) do
    case Float.parse(to_string(s)) do
      {f, ""} -> f
      _ -> Error.fail!("bad_value", "not a numeric value: " <> to_string(s))
    end
  end

  def int(v, default \\ nil) do
    case v do
      nil ->
        default

      n when is_integer(n) ->
        n

      n when is_binary(n) ->
        case Integer.parse(n) do
          {i, ""} -> i
          _ -> Error.fail!("bad_request", "not an integer: " <> inspect(n))
        end

      _ ->
        Error.fail!("bad_request", "not an integer")
    end
  end

  def sha256(s), do: :crypto.hash(:sha256, s) |> Base.encode16(case: :lower)

  def zeros, do: String.duplicate("0", 64)

  defp luhn_sum(chars, double_first) do
    chars
    |> Enum.reverse()
    |> Enum.with_index()
    |> Enum.reduce(0, fn {ch, i}, acc ->
      d = ch - ?0

      doubled =
        (rem(i, 2) == 0 and double_first) or (rem(i, 2) == 1 and not double_first)

      v = if doubled, do: (if d * 2 > 9, do: d * 2 - 9, else: d * 2), else: d
      acc + v
    end)
  end

  def luhn_check(payload) do
    sum = luhn_sum(String.to_charlist(payload), true)
    rem(10 - rem(sum, 10), 10)
  end

  def luhn_ok(full) do
    rem(luhn_sum(String.to_charlist(full), false), 10) == 0
  end

  def barcode(order_id, seq) do
    payload =
      String.pad_leading(Integer.to_string(order_id), 8, "0") <>
        String.pad_leading(Integer.to_string(seq), 2, "0")

    "VLA" <> payload <> Integer.to_string(luhn_check(payload))
  end

  def valid_barcode?(b) when is_binary(b) do
    Regex.match?(~r/^VLA[0-9]{11}$/, b) and luhn_ok(String.slice(b, 3, 11))
  end

  def valid_barcode?(_), do: false
end
