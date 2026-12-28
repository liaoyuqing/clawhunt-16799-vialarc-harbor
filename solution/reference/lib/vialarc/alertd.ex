defmodule Vialarc.Alertd do
  @moduledoc "Critical-result alert acknowledgment and escalation service."

  alias Vialarc.{Audit, DB, Error, Util}

  def ack(a) do
    Util.tx!(fn tx ->
      Util.read_only!(tx)
      id = Util.int(a["alert_id"])

      alert =
        case DB.one(tx, "SELECT id, order_id, test_code, status FROM alerts WHERE id = $1 FOR UPDATE", [id]) do
          nil -> Error.fail!("unknown_alert", "unknown alert")
          row -> row
        end

      [_id, order_id, test_code, status] = alert
      Util.require!(status == "open", "already_acked", "alert is no longer open")
      staff = Util.staff!(tx, a["actor"], ["nurse", "physician"])
      at = a["at"]
      Util.require!(is_binary(at) and at != "", "bad_request", "at is required")

      DB.q(tx, "UPDATE alerts SET status = 'acked', acked_by = $1, acked_at = $2::text::timestamptz WHERE id = $3", [staff.id, at, id])

      order_no = DB.one(tx, "SELECT order_no FROM orders WHERE id = $1", [order_id]) |> hd()

      DB.q(
        tx,
        "INSERT INTO outbox (aggregate_type, aggregate_id, event_type, dedupe_key, payload, created_at) VALUES ('alert',$1,'alert.acked',$2,$3::text::jsonb,$4::text::timestamptz)",
        [Integer.to_string(id), "alert.acked:" <> Integer.to_string(id), Jason.encode!(%{alert_id: id, order_no: order_no, test_code: test_code, acked_by: staff.id}), at]
      )

      Audit.append(tx, "alerts", Integer.to_string(id), "ack", %{"acked_by" => staff.id, "order" => order_no})
      %{alert_id: id, status: "acked", acked_by: staff.id}
    end)
  end

  def sweep(a) do
    Util.tx!(fn tx ->
      at = a["at"]
      Util.require!(is_binary(at) and at != "", "bad_request", "at is required")

      ids =
        DB.q(tx, "SELECT id, escalate_to FROM alerts WHERE status = 'open' AND ack_deadline <= $1::text::timestamptz ORDER BY id FOR UPDATE", [at]).rows
        |> Enum.map(fn [id, escalate_to] -> {id, escalate_to} end)

      Enum.each(ids, fn {id, escalate_to} ->
        DB.q(tx, "UPDATE alerts SET status = 'escalated', escalated_at = $1::text::timestamptz WHERE id = $2", [at, id])

        DB.q(
          tx,
          "INSERT INTO outbox (aggregate_type, aggregate_id, event_type, dedupe_key, payload, created_at) VALUES ('alert',$1,'alert.escalated',$2,$3::text::jsonb,$4::text::timestamptz)",
          [Integer.to_string(id), "alert.escalated:" <> Integer.to_string(id), Jason.encode!(%{alert_id: id, escalate_to: escalate_to}), at]
        )

        Audit.append(tx, "alerts", Integer.to_string(id), "escalate", %{"escalate_to" => escalate_to})
      end)

      %{escalated: length(ids), ids: Enum.map(ids, fn {id, _} -> id end)}
    end)
  end

  def get(a) do
    Util.tx!(fn tx ->
      {sql, params} =
        cond do
          a["alert_id"] != nil ->
            {"SELECT id, result_id, order_id, test_code, result_version, severity, status, COALESCE(acked_by, ''), COALESCE(escalate_to, '') FROM alerts WHERE id = $1", [Util.int(a["alert_id"])]}

          a["order_no"] != nil ->
            {"SELECT a.id, a.result_id, a.order_id, a.test_code, a.result_version, a.severity, a.status, COALESCE(a.acked_by, ''), COALESCE(a.escalate_to, '') FROM alerts a JOIN orders o ON o.id = a.order_id WHERE o.order_no = $1 ORDER BY a.id", [a["order_no"]]}

          true ->
            Error.fail!("bad_request", "alert_id or order_no is required")
        end

      DB.q(tx, sql, params).rows
      |> Enum.map(fn [id, result_id, order_id, test_code, result_version, severity, status, acked_by, escalate_to] ->
        %{alert_id: id, result_id: result_id, order_id: order_id, test_code: test_code, result_version: result_version, severity: severity, status: status, acked_by: acked_by, escalate_to: escalate_to}
      end)
    end)
  end
end
