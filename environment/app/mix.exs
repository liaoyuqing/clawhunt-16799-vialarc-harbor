defmodule Vialarc.MixProject do
  use Mix.Project

  def project do
    [
      app: :vialarc,
      version: "0.1.0",
      elixir: "~> 1.17",
      start_permanent: Mix.env() == :prod,
      escript: [main_module: Vialarc.CLI, path: "vialarc"],
      deps: deps()
    ]
  end

  def application do
    [extra_applications: [:logger, :crypto, :inets, :ssl]]
  end

  defp deps do
    [
      {:postgrex, "~> 0.19"},
      {:jason, "~> 1.4"}
    ]
  end
end
