defmodule Vialarc.Commands do
  @moduledoc "Command routing table for the vialarc escript."

  def run("db.migrate", _args), do: Vialarc.Schema.migrate()
  def run("order.ingest", args), do: Vialarc.Orderd.ingest(args)
  def run("order.amend", args), do: Vialarc.Orderd.amend(args)
  def run("order.get", args), do: Vialarc.Orderd.get(args)
  def run("specimen.bind", args), do: Vialarc.Orderd.bind(args)
  def run("tube.scan", args), do: Vialarc.Tubed.scan(args)
  def run("lab.set", args), do: Vialarc.Tubed.lab_set(args)
  def run("result.enter", args), do: Vialarc.Tubed.result_enter(args)
  def run("result.publish", args), do: Vialarc.Tubed.result_publish(args)
  def run("result.amend", args), do: Vialarc.Tubed.result_amend(args)
  def run("result.show", args), do: Vialarc.Tubed.result_show(args)
  def run("alert.ack", args), do: Vialarc.Alertd.ack(args)
  def run("alert.sweep", args), do: Vialarc.Alertd.sweep(args)
  def run("alert.get", args), do: Vialarc.Alertd.get(args)
  def run("audit.verify", args), do: Vialarc.Audit.verify(args)
  def run("backfill.run", args), do: Vialarc.Backfill.run(args)
  def run("reconcile.run", args), do: Vialarc.Backfill.reconcile(args)
  def run("cutover.run", args), do: Vialarc.Backfill.cutover(args)
  def run("rollback.run", args), do: Vialarc.Backfill.rollback(args)
  def run("state.get", args), do: Vialarc.Backfill.state(args)

  def run(cmd, _args) do
    Vialarc.Error.fail!("unknown_command", "unknown command: " <> to_string(cmd))
  end
end
