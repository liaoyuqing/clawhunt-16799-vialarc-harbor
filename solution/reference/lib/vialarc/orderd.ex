defmodule Vialarc.Orderd do
  @moduledoc "Order and specimen registration service."

  alias Vialarc.{Audit, DB, Util}

  def ingest(a) do
    Util.tx!(fn tx ->
      Util.read_only!(tx)
      order_no = a["order_no"]
      patient_ref = a["patient_ref"]
      scope = a["patient_scope"] || "adult"
      ordered_by = a["ordered_by"]
      at = a["at"]
      tests = a["tests"] || []

      Util.require!(is_binary(order_no) and order_no != "", "bad_request", "order_no is required")
      Util.require!(is_binary(patient_ref) and patient_ref != "", "bad_request", "patient_ref is required")
      Util.require!(scope in ["adult", "pediatric"], "bad_scope", "patient_scope must be adult or pediatric")
      Util.require!(is_binary(at) and at != "", "bad_request", "at is required")
      Util.require!(is_list(tests) and tests != [], "no_tests", "at least one test is required")
      Util.staff!(tx, ordered_by, ["physician", "technologist", "nurse"])

      Util.require!(
        DB.one(tx, "SELECT id FROM orders WHERE order_no = $1", [order_no]) == nil,
        "duplicate_order",
        "order already exists: " <> order_no
      )

      validate_tests!(tests)
      ensure_unique_codes!(tests)

      [order_id] =
        DB.one(
          tx,
          "INSERT INTO orders (order_no, patient_ref, patient_scope, ordered_by, current_version, created_at) VALUES ($1,$2,$3,$4,1,$5::text::timestamptz) RETURNING id",
          [order_no, patient_ref, scope, ordered_by, at]
        )

      prepared = prepare_tests(order_id, tests, 0)

      DB.q(
        tx,
        "INSERT INTO order_versions (order_id, version, tests, created_at) VALUES ($1,1,$2::text::jsonb,$3::text::timestamptz)",
        [order_id, Jason.encode!(prepared), at]
      )

      Enum.each(prepared, fn t ->
        DB.q(
          tx,
          "INSERT INTO specimens (barcode, order_id, order_version, test_code, tube_type, status, created_at) VALUES ($1,$2,1,$3,$4,'registered',$5::text::timestamptz)",
          [t["barcode"], order_id, t["code"], t["tube_type"], at]
        )
      end)

      Audit.append(tx, "orders", order_no, "create", %{
        "scope" => scope,
        "tests" => Enum.map_join(prepared, ",", & &1["code"])
      })

      %{
        order_id: order_id,
        order_no: order_no,
        version: 1,
        specimens: Enum.map(prepared, fn t -> %{barcode: t["barcode"], test_code: t["code"], tube_type: t["tube_type"]} end)
      }
    end)
  end

  def amend(a) do
    Util.tx!(fn tx ->
      Util.read_only!(tx)
      order = Util.order!(tx, a["order_no"])
      add = a["add_tests"] || []
      at = a["at"]
      Util.require!(is_list(add) and add != [], "no_tests", "add_tests must not be empty")
      Util.require!(is_binary(at) and at != "", "bad_request", "at is required")
      Util.staff!(tx, a["actor"], ["physician", "technologist", "nurse"])
      validate_tests!(add)

      existing = Util.tests!(tx, order.id, order.current_version)
      existing_codes = MapSet.new(existing, fn t -> t["code"] end)
      _ = existing_codes
      ensure_unique_codes!(existing ++ add)

      new_version = order.current_version + 1
      prepared = prepare_tests(order.id, add, length(existing))
      all = existing ++ prepared

      DB.q(
        tx,
        "INSERT INTO order_versions (order_id, version, tests, created_at) VALUES ($1,$2,$3::text::jsonb,$4::text::timestamptz)",
        [order.id, new_version, Jason.encode!(all), at]
      )

      Enum.each(prepared, fn t ->
        DB.q(
          tx,
          "INSERT INTO specimens (barcode, order_id, order_version, test_code, tube_type, status, created_at) VALUES ($1,$2,$3,$4,$5,'registered',$6::text::timestamptz)",
          [t["barcode"], order.id, new_version, t["code"], t["tube_type"], at]
        )
      end)

      DB.q(tx, "UPDATE orders SET current_version = $1 WHERE id = $2", [new_version, order.id])

      Audit.append(tx, "orders", order.order_no, "amend", %{
        "version" => new_version,
        "added" => Enum.map_join(prepared, ",", & &1["code"])
      })

      %{
        order_no: order.order_no,
        version: new_version,
        added: Enum.map(prepared, fn t -> %{barcode: t["barcode"], test_code: t["code"], tube_type: t["tube_type"]} end)
      }
    end)
  end

  def get(a) do
    Util.tx!(fn tx ->
      order = Util.order!(tx, a["order_no"], false)

      versions =
        DB.q(
          tx,
          ~s{SELECT version, tests::text, to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') FROM order_versions WHERE order_id = $1 ORDER BY version},
          [order.id]
        ).rows
        |> Enum.map(fn [version, tests, at] ->
          %{version: version, tests: Jason.decode!(tests), created_at: at}
        end)

      specimens =
        DB.q(
          tx,
          "SELECT barcode, order_version, test_code, tube_type, status FROM specimens WHERE order_id = $1 ORDER BY id",
          [order.id]
        ).rows
        |> Enum.map(fn [barcode, order_version, test_code, tube_type, status] ->
          %{barcode: barcode, order_version: order_version, test_code: test_code, tube_type: tube_type, status: status}
        end)

      %{
        order_no: order.order_no,
        patient_ref: order.patient_ref,
        patient_scope: order.patient_scope,
        current_version: order.current_version,
        versions: versions,
        specimens: specimens
      }
    end)
  end

  def bind(a) do
    Util.tx!(fn tx ->
      Util.read_only!(tx)
      order = Util.order!(tx, a["order_no"])
      tests = Util.tests!(tx, order.id, order.current_version)
      _entry = Util.test_entry!(tests, a["test_code"])
      barcode = a["barcode"]
      tube_type = a["tube_type"]
      at = a["at"]

      Util.require!(Util.valid_barcode?(barcode), "bad_barcode", "barcode fails VLA/Luhn validation")
      Util.require!(is_binary(tube_type) and tube_type != "", "bad_request", "tube_type is required")
      Util.require!(is_binary(at) and at != "", "bad_request", "at is required")

      Util.require!(
        DB.one(tx, "SELECT id FROM specimens WHERE barcode = $1", [barcode]) == nil,
        "duplicate_barcode",
        "barcode already registered"
      )

      [id] =
        DB.one(
          tx,
          "INSERT INTO specimens (barcode, order_id, order_version, test_code, tube_type, status, created_at) VALUES ($1,$2,$3,$4,$5,'registered',$6::text::timestamptz) RETURNING id",
          [barcode, order.id, order.current_version, a["test_code"], tube_type, at]
        )

      Audit.append(tx, "specimens", barcode, "bind", %{"order" => order.order_no, "test" => a["test_code"]})
      %{specimen_id: id, barcode: barcode, order_no: order.order_no, test_code: a["test_code"], tube_type: tube_type}
    end)
  end

  defp validate_tests!(tests) do
    Enum.each(tests, fn t ->
      Util.require!(is_map(t), "bad_request", "each test must be an object")

      Util.require!(
        is_binary(t["code"]) and t["code"] != "",
        "bad_request",
        "test code is required"
      )

      Util.require!(
        is_binary(t["tube_type"]) and t["tube_type"] != "",
        "bad_request",
        "tube_type is required"
      )
    end)
  end

  defp ensure_unique_codes!(tests) do
    codes = Enum.map(tests, fn t -> t["code"] end)

    Util.require!(
      length(codes) == length(Enum.uniq(codes)),
      "duplicate_test",
      "test codes must be unique within an order version"
    )
  end

  defp prepare_tests(order_id, tests, offset) do
    tests
    |> Enum.with_index(1)
    |> Enum.map(fn {t, idx} ->
      %{
        "code" => t["code"],
        "version" => to_string(t["version"] || "v1"),
        "tube_type" => t["tube_type"],
        "barcode" => Util.barcode(order_id, offset + idx)
      }
    end)
  end
end
