defmodule Vialarc.Audit do
  @moduledoc "Append-only SHA-256 hash chain with an anchor row."

  alias Vialarc.{DB, Util}

  def append(tx, table, key, action, data \\ %{}) do
    head = DB.one(tx, "SELECT seq, hash FROM audit_head WHERE id = 1 FOR UPDATE")

    {seq, prev} =
      case head do
        nil -> {0, Util.zeros()}
        [s, h] -> {s, h}
      end

    data_text =
      data
      |> Enum.map(fn {k, v} -> {to_string(k), to_string(v)} end)
      |> Enum.sort()
      |> Enum.map_join(",", fn {k, v} -> k <> "=" <> v end)

    payload = Enum.join([table, key, action, data_text], "|")
    hash = Util.sha256(prev <> payload)
    new_seq = seq + 1

    DB.q(
      tx,
      "INSERT INTO audit_entries (seq, table_name, row_key, action, data, prev_hash, entry_hash, created_at) VALUES ($1,$2,$3,$4,$5,$6,$7, now())",
      [new_seq, table, key, action, data_text, prev, hash]
    )

    DB.q(
      tx,
      "INSERT INTO audit_head (id, seq, hash) VALUES (1, $1, $2) ON CONFLICT (id) DO UPDATE SET seq = EXCLUDED.seq, hash = EXCLUDED.hash",
      [new_seq, hash]
    )

    new_seq
  end

  def verify(_args) do
    Util.tx!(fn tx ->
      rows =
        DB.q(
          tx,
          "SELECT seq, table_name, row_key, action, data, prev_hash, entry_hash FROM audit_entries ORDER BY seq"
        ).rows

      head = DB.one(tx, "SELECT seq, hash FROM audit_head WHERE id = 1")

      {valid, error, count, prev_expected} =
        Enum.reduce_while(rows, {true, nil, 0, Util.zeros()}, fn [seq, table, key, action, data, prev, entry],
                                                                 {_valid, _err, count, prev_expected} ->
          expected_seq = count + 1
          payload = Enum.join([table, key, action, data], "|")
          want = Util.sha256(prev_expected <> payload)

          cond do
            seq != expected_seq ->
              {:halt, {false, "audit_gap", count, prev_expected}}

            prev != prev_expected or want != entry ->
              {:halt, {false, "audit_hash_mismatch", count, prev_expected}}

            true ->
              {:cont, {true, nil, count + 1, entry}}
          end
        end)

      {head_ok, error} =
        case head do
          [head_seq, head_hash] ->
            if valid and head_seq == count and head_hash == prev_expected do
              {true, nil}
            else
              {false, error || "audit_head_mismatch"}
            end

          nil ->
            {false, error || "audit_head_mismatch"}
        end

      %{
        valid: valid and head_ok,
        checked: count,
        head_seq: (case head do
          [s, _h] -> s
          _ -> 0
        end),
        error: error
      }
    end)
  end
end
