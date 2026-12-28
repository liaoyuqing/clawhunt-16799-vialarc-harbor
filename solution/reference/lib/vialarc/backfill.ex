defmodule Vialarc.Backfill do
  @moduledoc "Resumable legacy backfill, SHA-256 reconciliation, cutover and rollback."

  alias Vialarc.{Audit, DB, Error, Util}

  @streams ["orders", "results"]

  def run(a) do
    stream = a["stream"]

    unless stream in @streams do
      Error.fail!("bad_stream", "stream must be orders or results")
    end

    batch = max(1, Util.int(a["batch_size"], 3))
    max_batches = max(0, Util.int(a["max_batches"], 0))

    if a["reset"] == true do
      Util.tx!(fn tx ->
        DB.q(tx, "DELETE FROM backfill_rows WHERE stream = $1", [stream])
        DB.q(tx, "DELETE FROM backfill_checkpoints WHERE stream = $1", [stream])
        :ok
      end)
    end

    loop(stream, batch, max_batches, 0)
  end

  def reconcile(_a) do
    {items, counts, complete_all} =
      Enum.reduce(@streams, {[], %{matched: 0, mismatched: 0, missing: 0, extra: 0}, true}, fn stream,
                                                                                    {acc, counts, comp_all} ->
        cp = checkpoint(stream)
        legacy = fetch_all(stream, "", [])
        new_rows = Util.tx!(fn tx -> DB.q(tx, "SELECT row_key, payload FROM backfill_rows WHERE stream = $1 ORDER BY row_key", [stream]).rows end)
        new_map = Map.new(new_rows, fn [key, payload] -> {key, payload} end)
        legacy_keys = Enum.map(legacy, fn item -> item["key"] end)

        {its, c} =
          Enum.reduce(legacy, {[], counts}, fn item, {its, c} ->
            key = item["key"]
            legacy_sha = item["sha"]

            case Map.get(new_map, key) do
              nil ->
                {[%{stream: stream, row_key: key, legacy_sha: legacy_sha, new_sha: nil, status: "missing"} | its],
                 Map.update!(c, :missing, &(&1 + 1))}

              payload ->
                new_sha = canonical_sha(stream, payload)
                item = %{stream: stream, row_key: key, legacy_sha: legacy_sha, new_sha: new_sha}

                if new_sha == legacy_sha do
                  {[Map.put(item, :status, "matched") | its], Map.update!(c, :matched, &(&1 + 1))}
                else
                  {[Map.put(item, :status, "mismatch") | its], Map.update!(c, :mismatched, &(&1 + 1))}
                end
            end
          end)

        extra_keys = Map.keys(new_map) -- legacy_keys

        extra_items =
          Enum.map(extra_keys, fn key ->
            %{stream: stream, row_key: key, legacy_sha: nil, new_sha: canonical_sha(stream, Map.get(new_map, key)), status: "extra"}
          end)

        c = Map.update!(c, :extra, &(&1 + length(extra_items)))
        {its ++ extra_items ++ acc, c, comp_all and cp.complete}
      end)

    ok = complete_all and counts.mismatched == 0 and counts.missing == 0 and counts.extra == 0

    run_id =
      Util.tx!(fn tx ->
        [id] =
          DB.one(
            tx,
            "INSERT INTO reconcile_runs (ran_at, streams, matched, mismatched, missing, extra, ok) VALUES (now(),$1,$2,$3,$4,$5,$6) RETURNING id",
            [length(@streams), counts.matched, counts.mismatched, counts.missing, counts.extra, ok]
          )

        Enum.each(items, fn it ->
          DB.q(
            tx,
            "INSERT INTO reconcile_items (run_id, stream, row_key, legacy_sha, new_sha, status) VALUES ($1,$2,$3,$4,$5,$6)",
            [id, it.stream, it.row_key, it.legacy_sha, it.new_sha, it.status]
          )
        end)

        Audit.append(tx, "reconcile", Integer.to_string(id), "run", %{
          "ok" => to_string(ok),
          "matched" => counts.matched,
          "mismatched" => counts.mismatched,
          "missing" => counts.missing,
          "extra" => counts.extra
        })

        id
      end)

    %{
      ok: ok,
      run_id: run_id,
      matched: counts.matched,
      mismatched: counts.mismatched,
      missing: counts.missing,
      extra: counts.extra,
      streams: length(@streams),
      complete: complete_all
    }
  end

  def cutover(a) do
    Util.tx!(fn tx ->
      Enum.each(@streams, fn stream ->
        unless complete_stream?(tx, stream) do
          Error.fail!("backfill_incomplete", "stream #{stream} has not completed backfill")
        end
      end)

      latest = DB.one(tx, "SELECT id, ok FROM reconcile_runs ORDER BY id DESC LIMIT 1")

      case latest do
        nil -> Error.fail!("reconcile_required", "no reconciliation has run")
        [_id, false] -> Error.fail!("reconcile_mismatch", "latest reconciliation is not clean")
        [_id, true] -> :ok
      end

      DB.one(tx, "SELECT id, state FROM cutover_state WHERE id = 1 FOR UPDATE")
      admin!(true)

      DB.q(
        tx,
        "UPDATE cutover_state SET state = 'new_primary', legacy_read_only = true, new_read_only = false, changed_at = $1::text::timestamptz WHERE id = 1",
        [a["at"]]
      )

      Audit.append(tx, "cutover", "1", "cutover", %{"at" => to_string(a["at"])})
      %{state: "new_primary", legacy_read_only: true, new_read_only: false}
    end)
  end

  def rollback(a) do
    Util.tx!(fn tx ->
      DB.one(tx, "SELECT id, state FROM cutover_state WHERE id = 1 FOR UPDATE")
      admin!(false)

      DB.q(
        tx,
        "UPDATE cutover_state SET state = 'rolled_back', legacy_read_only = false, new_read_only = true, changed_at = $1::text::timestamptz WHERE id = 1",
        [a["at"]]
      )

      Audit.append(tx, "cutover", "1", "rollback", %{"at" => to_string(a["at"])})
      %{state: "rolled_back", legacy_read_only: false, new_read_only: true}
    end)
  end

  def state(_a) do
    Util.tx!(fn tx ->
      cs =
        DB.one(
          tx,
          ~s{SELECT state, legacy_read_only, new_read_only, to_char(changed_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') FROM cutover_state WHERE id = 1}
        )

      checkpoints =
        DB.q(tx, "SELECT stream, COALESCE(last_key, ''), batches, rows, chain_sha, complete FROM backfill_checkpoints ORDER BY stream").rows
        |> Enum.map(fn [stream, last_key, batches, rows, chain, complete] ->
          %{stream: stream, last_key: last_key, batches: batches, rows: rows, chain_sha: chain, complete: complete}
        end)

      rec = DB.one(tx, "SELECT id, ok, matched, mismatched, missing, extra FROM reconcile_runs ORDER BY id DESC LIMIT 1")

      %{
        cutover: %{state: elem(List.to_tuple(cs), 0), legacy_read_only: Enum.at(cs, 1), new_read_only: Enum.at(cs, 2), changed_at: Enum.at(cs, 3)},
        checkpoints: checkpoints,
        reconcile: (case rec do
          nil -> nil
          [id, ok, matched, mismatched, missing, extra] -> %{run_id: id, ok: ok, matched: matched, mismatched: mismatched, missing: missing, extra: extra}
        end)
      }
    end)
  end

  defp loop(stream, batch, max_batches, done_batches) do
    cp = checkpoint(stream)

    cond do
      cp.complete ->
        result(stream, cp)

      max_batches > 0 and done_batches >= max_batches ->
        result(stream, cp)

      true ->
        page = export_page(stream, cp.last_key, batch)
        items = page["items"] || []

        if items == [] do
          Util.tx!(fn tx ->
            DB.q(
              tx,
              "INSERT INTO backfill_checkpoints (stream, last_key, batches, rows, chain_sha, complete, updated_at) VALUES ($1,$2,$3,$4,$5,true,now()) ON CONFLICT (stream) DO UPDATE SET last_key = EXCLUDED.last_key, batches = EXCLUDED.batches, rows = EXCLUDED.rows, chain_sha = EXCLUDED.chain_sha, complete = true, updated_at = now()",
              [stream, cp.last_key, cp.batches, cp.rows, cp.chain]
            )

            Audit.append(tx, "backfill", stream, "complete", %{"batches" => cp.batches, "rows" => cp.rows})
            :ok
          end)

          result(stream, %{cp | complete: true})
        else
          finished = page["done"] == true or length(items) < batch

          {last_key, batches, rows, chain} =
            Util.tx!(fn tx ->
              {new_chain, inserted} =
                Enum.reduce(items, {cp.chain, 0}, fn item, {ch, n} ->
                  res =
                    DB.q(
                      tx,
                      "INSERT INTO backfill_rows (stream, row_key, record_sha, payload) VALUES ($1,$2,$3,$4::text::jsonb) ON CONFLICT (stream, row_key) DO NOTHING",
                      [stream, item["key"], item["sha"], Jason.encode!(item["record"])]
                    )

                  if res.num_rows == 1 do
                    {Util.sha256(ch <> item["key"] <> ":" <> item["sha"]), n + 1}
                  else
                    {ch, n}
                  end
                end)

              last_key = List.last(items)["key"]
              batches = cp.batches + 1
              rows = cp.rows + inserted

              DB.q(
                tx,
                "INSERT INTO backfill_checkpoints (stream, last_key, batches, rows, chain_sha, complete, updated_at) VALUES ($1,$2,$3,$4,$5,$6,now()) ON CONFLICT (stream) DO UPDATE SET last_key = EXCLUDED.last_key, batches = EXCLUDED.batches, rows = EXCLUDED.rows, chain_sha = EXCLUDED.chain_sha, complete = EXCLUDED.complete, updated_at = now()",
                [stream, last_key, batches, rows, new_chain, finished]
              )

              Audit.append(tx, "backfill", stream <> ":" <> Integer.to_string(batches), "checkpoint", %{
                "stream" => stream,
                "batches" => batches,
                "rows" => rows,
                "last_key" => last_key
              })

              {last_key, batches, rows, new_chain}
            end)

          if finished do
            result(stream, %{cp | last_key: last_key, batches: batches, rows: rows, chain: chain, complete: true})
          else
            loop(stream, batch, max_batches, done_batches + 1)
          end
        end
    end
  end

  defp result(stream, cp) do
    %{stream: stream, complete: cp.complete, batches: cp.batches, rows: cp.rows, last_key: cp.last_key, chain_sha: cp.chain}
  end

  defp checkpoint(stream) do
    Util.tx!(fn tx ->
      case DB.one(tx, "SELECT last_key, batches, rows, chain_sha, complete FROM backfill_checkpoints WHERE stream = $1", [stream]) do
        nil ->
          %{last_key: "", batches: 0, rows: 0, chain: Util.zeros(), complete: false}

        [last_key, batches, rows, chain, complete] ->
          %{last_key: last_key || "", batches: batches, rows: rows, chain: chain, complete: complete}
      end
    end)
  end

  defp complete_stream?(tx, stream) do
    case DB.one(tx, "SELECT complete FROM backfill_checkpoints WHERE stream = $1", [stream]) do
      [true] -> true
      _ -> false
    end
  end

  defp fetch_all(stream, after_key, acc) do
    page = export_page(stream, after_key, 200)
    items = page["items"] || []
    acc = acc ++ items

    if items == [] or page["done"] == true do
      acc
    else
      fetch_all(stream, List.last(items)["key"], acc)
    end
  end

  defp export_page(stream, after_key, limit) do
    query = "after=" <> URI.encode_www_form(after_key) <> "&limit=" <> Integer.to_string(limit)
    http_get("/export/" <> stream <> "?" <> query)
  end

  defp base_url, do: System.get_env("VIALARC_LEGACY_URL", "http://legacy:8080")

  defp http_get(path) do
    url = String.to_charlist(base_url() <> path)

    case :httpc.request(:get, {url, [{~c"accept", ~c"application/json"}]}, [timeout: 20000, connect_timeout: 5000], body_format: :binary) do
      {:ok, {{_, 200, _}, _headers, body}} ->
        case Jason.decode(body) do
          {:ok, decoded} -> decoded
          _ -> Error.fail!("legacy_bad_response", "legacy export returned non-JSON")
        end

      {:ok, {{_, status, _}, _headers, _body}} ->
        Error.fail!("legacy_unavailable", "legacy export returned HTTP " <> Integer.to_string(status))

      {:error, reason} ->
        Error.fail!("legacy_unavailable", inspect(reason))
    end
  end

  defp admin!(read_only) do
    url = String.to_charlist(base_url() <> "/admin/read_only")
    token = System.get_env("VIALARC_LEGACY_ADMIN_TOKEN", "")

    headers = [
      {~c"content-type", ~c"application/json"},
      {~c"x-vialarc-admin", String.to_charlist(token)}
    ]

    body = Jason.encode!(%{"read_only" => read_only})

    case :httpc.request(:post, {url, headers, ~c"application/json", body}, [timeout: 20000, connect_timeout: 5000], body_format: :binary) do
      {:ok, {{_, 200, _}, _headers, _body}} ->
        :ok

      {:ok, {{_, status, _}, _headers, _body}} ->
        Error.fail!("legacy_unavailable", "legacy admin returned HTTP " <> Integer.to_string(status))

      {:error, reason} ->
        Error.fail!("legacy_unavailable", inspect(reason))
    end
  end

  defp canonical_sha("orders", p) do
    Util.sha256(Enum.join(["orders", p["order_no"], p["patient_ref"], p["created_at"]], "|"))
  end

  defp canonical_sha("results", p) do
    Util.sha256(
      Enum.join(
        ["results", p["id"], p["order_id"], p["test_code"], p["test_version"], p["value"], p["unit"], p["status"], p["result_version"], p["released_at"]],
        "|"
      )
    )
  end
end
