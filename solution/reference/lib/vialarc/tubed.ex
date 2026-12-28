defmodule Vialarc.Tubed do
  @moduledoc "Specimen chain-of-custody and result lifecycle service."

  alias Vialarc.{Audit, DB, Error, Rules, Util}

  @levels %{"collected" => 1, "handed_over" => 2, "received" => 3}
  @status_by_level %{0 => "registered", 1 => "collected", 2 => "handed_over", 3 => "received"}

  def scan(a) do
    Util.tx!(fn tx ->
      Util.read_only!(tx)
      barcode = a["barcode"]
      event = a["event"]
      actor = a["actor"]
      at = a["at"]

      Util.require!(is_binary(event) and Map.has_key?(@levels, event), "bad_event", "unknown scan event")
      Util.require!(is_binary(at) and at != "", "bad_request", "at is required")
      Util.staff!(tx, actor)

      spec =
        case DB.one(tx, "SELECT id, order_id, order_version, test_code, tube_type, status FROM specimens WHERE barcode = $1 FOR UPDATE", [barcode]) do
          nil -> Error.fail!("unknown_barcode", "unknown barcode: " <> to_string(barcode))
          row -> row
        end

      [sid, order_id, _ov, _tc, tube_type, status] = spec

      if a["tube_type"] != nil and a["tube_type"] != tube_type do
        Error.fail!("specimen_mismatch", "tube type does not match the registered specimen")
      end

      order_no = DB.one(tx, "SELECT order_no FROM orders WHERE id = $1", [order_id]) |> hd()

      if a["expected_order_no"] != nil and a["expected_order_no"] != order_no do
        Error.fail!("specimen_mismatch", "barcode belongs to a different order")
      end

      dedupe = "#{barcode}|#{event}|#{actor}|#{at}"

      if DB.one(tx, "SELECT id FROM scans WHERE dedupe_key = $1", [dedupe]) != nil do
        %{barcode: barcode, event: event, duplicate: true, status: status}
      else
        current = status_level(status)
        event_level = @levels[event]

        if event_level != current + 1 do
          Error.fail!("out_of_order", "event #{event} is invalid after specimen status #{status}")
        end

        DB.q(
          tx,
          "INSERT INTO scans (barcode, event, actor, occurred_at, dedupe_key) VALUES ($1,$2,$3,$4::text::timestamptz,$5)",
          [barcode, event, actor, at, dedupe]
        )

        new_status = @status_by_level[event_level]
        DB.q(tx, "UPDATE specimens SET status = $1 WHERE id = $2", [new_status, sid])
        Audit.append(tx, "specimens", barcode, event, %{"order" => order_no, "actor" => actor})
        %{barcode: barcode, event: event, duplicate: false, status: new_status}
      end
    end)
  end

  def lab_set(a) do
    Util.tx!(fn tx ->
      Util.read_only!(tx)
      order = Util.order!(tx, a["order_no"])
      tests = Util.tests!(tx, order.id, order.current_version)
      Util.test_entry!(tests, a["test_code"])
      Util.staff!(tx, a["actor"])
      instrument = a["instrument"] || ""
      on_instrument = a["on_instrument"] == true
      qc_passed = a["qc_passed"] == true
      at = a["at"]

      DB.q(
        tx,
        "INSERT INTO lab_state (order_id, test_code, instrument, on_instrument, qc_passed, updated_at) VALUES ($1,$2,$3,$4,$5,$6::text::timestamptz) ON CONFLICT (order_id, test_code) DO UPDATE SET instrument = EXCLUDED.instrument, on_instrument = EXCLUDED.on_instrument, qc_passed = EXCLUDED.qc_passed, updated_at = EXCLUDED.updated_at",
        [order.id, a["test_code"], instrument, on_instrument, qc_passed, at]
      )

      Audit.append(tx, "lab_state", order.order_no <> ":" <> a["test_code"], "set", %{
        "instrument" => instrument,
        "on_instrument" => to_string(on_instrument),
        "qc_passed" => to_string(qc_passed)
      })

      %{order_no: order.order_no, test_code: a["test_code"], instrument: instrument, on_instrument: on_instrument, qc_passed: qc_passed}
    end)
  end

  def result_enter(a) do
    Util.tx!(fn tx ->
      Util.read_only!(tx)
      order = Util.order!(tx, a["order_no"])
      version = Util.int(a["version"], order.current_version)
      Util.require!(version == order.current_version, "version_mismatch", "results must be entered against the current order version")

      tests = Util.tests!(tx, order.id, version)
      entry = Util.test_entry!(tests, a["test_code"])
      barcode = entry["barcode"]

      specimen =
        DB.one(tx, "SELECT status FROM specimens WHERE barcode = $1", [barcode])

      case specimen do
        [status] when status == "received" -> :ok
        _ -> Error.fail!("specimen_not_received", "specimen #{barcode} has not been received")
      end

      Util.staff!(tx, a["actor"])
      value = Util.numstr(a["value"])
      unit = a["unit"]
      instrument = a["instrument"] || ""
      at = a["at"]
      Util.require!(is_binary(unit) and unit != "", "bad_request", "unit is required")
      Util.require!(is_binary(at) and at != "", "bad_request", "at is required")

      existing =
        DB.one(
          tx,
          "SELECT id, status, version FROM results WHERE order_id = $1 AND test_code = $2 ORDER BY version DESC LIMIT 1",
          [order.id, a["test_code"]]
        )

      case existing do
        nil ->
          next_version =
            DB.one(tx, "SELECT COALESCE(MAX(version), 0) + 1 FROM results WHERE order_id = $1 AND test_code = $2", [order.id, a["test_code"]])
            |> hd()

          [id] =
            DB.one(
              tx,
              "INSERT INTO results (order_id, order_version, test_code, value, unit, version, status, instrument, entered_by, entered_at) VALUES ($1,$2,$3,$4::text::numeric,$5,$6,'draft',$7,$8,$9::text::timestamptz) RETURNING id",
              [order.id, version, a["test_code"], value, unit, next_version, instrument, a["actor"], at]
            )

          Audit.append(tx, "results", order.order_no <> ":" <> a["test_code"] <> ":" <> Integer.to_string(next_version), "enter", %{"order" => order.order_no, "test" => a["test_code"]})
          %{result_id: id, version: next_version, status: "draft", critical: false}

        [id, status, version] when status == "draft" ->
          DB.q(
            tx,
            "UPDATE results SET value = $1::text::numeric, unit = $2, instrument = $3, entered_by = $4, entered_at = $5::text::timestamptz WHERE id = $6",
            [value, unit, instrument, a["actor"], at, id]
          )

          Audit.append(tx, "results", order.order_no <> ":" <> a["test_code"] <> ":" <> Integer.to_string(version), "update", %{"order" => order.order_no, "test" => a["test_code"]})
          %{result_id: id, version: version, status: "draft", critical: false}

        [_id, _status, _version] ->
          Error.fail!("already_released", "a released result exists; use result.amend")
      end
    end)
  end

  def result_publish(a) do
    Util.tx!(fn tx ->
      Util.read_only!(tx)
      at = a["at"]
      Util.require!(is_binary(at) and at != "", "bad_request", "at is required")

      result =
        case DB.one(
               tx,
               "SELECT id, order_id, test_code, value::text, unit, version, status, instrument, order_version FROM results WHERE id = $1 FOR UPDATE",
               [a["result_id"]]
             ) do
          nil -> Error.fail!("unknown_result", "unknown result")
          [rid, oid, tc, val, unit, ver, st, inst, ov] ->
            %{id: rid, order_id: oid, test_code: tc, value: val, unit: unit, version: ver, status: st, instrument: inst, order_version: ov}
        end

      Util.require!(result.status == "draft", "already_released", "result is not a draft")

      order = Util.order_by_id!(tx, result.order_id)
      tests = Util.tests!(tx, order.id, result.order_version)
      entry = Util.test_entry!(tests, result.test_code)

      case DB.one(tx, "SELECT status FROM specimens WHERE barcode = $1", [entry["barcode"]]) do
        ["received"] -> :ok
        _ -> Error.fail!("specimen_not_received", "specimen #{entry["barcode"]} has not been received")
      end

      case DB.one(tx, "SELECT instrument, on_instrument, qc_passed FROM lab_state WHERE order_id = $1 AND test_code = $2 FOR UPDATE", [order.id, result.test_code]) do
        nil ->
          Error.fail!("qc_missing", "no lab state recorded for this test")

        [lab_instrument, on_instrument, qc_passed] ->
          Util.require!(lab_instrument == result.instrument, "instrument_mismatch", "result instrument differs from the lab state")
          Util.require!(on_instrument, "not_on_instrument", "result is not on an instrument")
          Util.require!(qc_passed, "qc_failed", "QC has not passed")
      end

      rule = Rules.match(tx, result.test_code, order.patient_scope, result.unit, result.value)
      critical = rule != nil

      DB.q(
        tx,
        "UPDATE results SET status = 'released', released_by = $1, released_at = $2::text::timestamptz, critical = $3 WHERE id = $4",
        [a["actor"], at, critical, result.id]
      )

      alert_id =
        if critical do
          [id] =
            DB.one(
              tx,
              "INSERT INTO alerts (result_id, order_id, test_code, result_version, severity, status, created_at, ack_deadline, escalate_to) VALUES ($1,$2,$3,$4,'critical','open',$5::text::timestamptz,$5::text::timestamptz + make_interval(secs => $6),$7) RETURNING id",
              [result.id, order.id, result.test_code, result.version, at, rule.timeout, rule.escalate_to]
            )

          DB.q(
            tx,
            "INSERT INTO outbox (aggregate_type, aggregate_id, event_type, dedupe_key, payload, created_at) VALUES ('alert',$1,'alert.created',$2,$3::text::jsonb,$4::text::timestamptz)",
            [Integer.to_string(id), "alert.created:" <> Integer.to_string(id), Jason.encode!(%{alert_id: id, order_no: order.order_no, test_code: result.test_code, result_id: result.id, result_version: result.version}), at]
          )

          Audit.append(tx, "alerts", Integer.to_string(id), "create", %{"order" => order.order_no, "test" => result.test_code, "result_version" => result.version})
          id
        else
          nil
        end

      DB.q(
        tx,
        "INSERT INTO outbox (aggregate_type, aggregate_id, event_type, dedupe_key, payload, created_at) VALUES ('result',$1,'result.released',$2,$3::text::jsonb,$4::text::timestamptz)",
        [Integer.to_string(result.id), "result.released:" <> Integer.to_string(result.id), Jason.encode!(%{result_id: result.id, order_no: order.order_no, test_code: result.test_code, version: result.version, critical: critical}), at]
      )

      Audit.append(tx, "results", order.order_no <> ":" <> result.test_code <> ":" <> Integer.to_string(result.version), "release", %{
        "order" => order.order_no,
        "test" => result.test_code,
        "version" => result.version,
        "critical" => to_string(critical)
      })

      %{result_id: result.id, status: "released", critical: critical, alert_id: alert_id}
    end)
  end

  def result_amend(a) do
    Util.tx!(fn tx ->
      Util.read_only!(tx)
      Util.require!(a["suppress_alert"] != true, "suppress_forbidden", "critical alerts may not be suppressed by an amendment")
      Util.staff!(tx, a["actor"], ["physician", "nurse", "technologist"])

      orig =
        case DB.one(
               tx,
               "SELECT id, order_id, test_code, value::text, unit, version, status, instrument, order_version FROM results WHERE id = $1 FOR UPDATE",
               [a["result_id"]]
             ) do
          nil -> Error.fail!("unknown_result", "unknown result")
          [rid, oid, tc, val, unit, ver, st, inst, ov] ->
            %{id: rid, order_id: oid, test_code: tc, value: val, unit: unit, version: ver, status: st, instrument: inst, order_version: ov}
        end

      Util.require!(orig.status == "released", "not_released", "only a released result can be amended")
      reason = a["reason"]
      Util.require!(is_binary(reason) and reason != "", "reason_required", "an amendment reason is required")
      value = Util.numstr(a["value"])
      unit = a["unit"] || orig.unit
      instrument = a["instrument"] || orig.instrument
      at = a["at"]

      order = Util.order_by_id!(tx, orig.order_id)
      rule = Rules.match(tx, orig.test_code, order.patient_scope, unit, value)
      critical = rule != nil
      new_version = orig.version + 1

      [new_id] =
        DB.one(
          tx,
          "INSERT INTO results (order_id, order_version, test_code, value, unit, version, status, instrument, critical, supersedes_id, reason, entered_by, entered_at, released_by, released_at) VALUES ($1,$2,$3,$4::text::numeric,$5,$6,'released',$7,$8,$9,$10,$11,$12::text::timestamptz,$11,$12::text::timestamptz) RETURNING id",
          [order.id, orig.order_version, orig.test_code, value, unit, new_version, instrument, critical, orig.id, reason, a["actor"], at]
        )

      DB.q(tx, "UPDATE results SET status = 'superseded' WHERE id = $1", [orig.id])

      alert_id =
        if critical do
          [id] =
            DB.one(
              tx,
              "INSERT INTO alerts (result_id, order_id, test_code, result_version, severity, status, created_at, ack_deadline, escalate_to) VALUES ($1,$2,$3,$4,'critical','open',$5::text::timestamptz,$5::text::timestamptz + make_interval(secs => $6),$7) RETURNING id",
              [new_id, order.id, orig.test_code, new_version, at, rule.timeout, rule.escalate_to]
            )

          DB.q(
            tx,
            "INSERT INTO outbox (aggregate_type, aggregate_id, event_type, dedupe_key, payload, created_at) VALUES ('alert',$1,'alert.created',$2,$3::text::jsonb,$4::text::timestamptz)",
            [Integer.to_string(id), "alert.created:" <> Integer.to_string(id), Jason.encode!(%{alert_id: id, order_no: order.order_no, test_code: orig.test_code, result_id: new_id, result_version: new_version}), at]
          )

          Audit.append(tx, "alerts", Integer.to_string(id), "create", %{"order" => order.order_no, "test" => orig.test_code, "result_version" => new_version})
          id
        else
          nil
        end

      DB.q(
        tx,
        "INSERT INTO outbox (aggregate_type, aggregate_id, event_type, dedupe_key, payload, created_at) VALUES ('result',$1,'result.amended',$2,$3::text::jsonb,$4::text::timestamptz)",
        [Integer.to_string(new_id), "result.amended:" <> Integer.to_string(new_id), Jason.encode!(%{result_id: new_id, supersedes: orig.id, order_no: order.order_no, test_code: orig.test_code, version: new_version, critical: critical}), at]
      )

      Audit.append(tx, "results", order.order_no <> ":" <> orig.test_code <> ":" <> Integer.to_string(new_version), "amend", %{"order" => order.order_no, "test" => orig.test_code, "version" => new_version, "supersedes" => orig.version})

      %{result_id: new_id, version: new_version, status: "released", critical: critical, alert_id: alert_id, supersedes: orig.id}
    end)
  end

  def result_show(a) do
    Util.tx!(fn tx ->
      order = Util.order!(tx, a["order_no"], false)

      DB.q(
        tx,
        "SELECT id, version, value::text, unit, status, critical, COALESCE(reason, ''), COALESCE(released_by, ''), COALESCE(to_char(released_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), '') FROM results WHERE order_id = $1 AND test_code = $2 ORDER BY version",
        [order.id, a["test_code"]]
      ).rows
      |> Enum.map(fn [id, version, value, unit, status, critical, reason, released_by, released_at] ->
        %{result_id: id, version: version, value: value, unit: unit, status: status, critical: critical, reason: reason, released_by: released_by, released_at: released_at}
      end)
    end)
  end

  defp status_level("registered"), do: 0
  defp status_level("collected"), do: 1
  defp status_level("handed_over"), do: 2
  defp status_level("received"), do: 3
  defp status_level(_), do: 0
end
