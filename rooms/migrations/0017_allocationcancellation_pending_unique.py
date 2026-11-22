from django.db import migrations, models


CONSTRAINT_NAME = "unique_pending_cancellation_per_allocation"
PENDING_KEY_COLUMN = "pending_allocation_id"


def add_pending_cancellation_constraint(apps, schema_editor):
    cancellation_model = apps.get_model("rooms", "AllocationCancellation")
    connection = schema_editor.connection

    if connection.vendor == "mysql":
        quote_name = schema_editor.quote_name
        table_name = quote_name(cancellation_model._meta.db_table)
        column_name = quote_name(PENDING_KEY_COLUMN)
        status_column = quote_name("status")
        allocation_column = quote_name("allocation_id")
        index_name = quote_name(CONSTRAINT_NAME)
        duplicate_query = (
            "SELECT {allocation}, COUNT(*) "
            "FROM {table} "
            "WHERE {status} = %s "
            "GROUP BY {allocation} "
            "HAVING COUNT(*) > 1 "
            "ORDER BY {allocation} "
            "LIMIT 1"
        ).format(
            allocation=allocation_column,
            table=table_name,
            status=status_column,
        )
        with connection.cursor() as cursor:
            cursor.execute(duplicate_query, ["PENDING"])
            duplicate = cursor.fetchone()
        if duplicate:
            raise RuntimeError(
                "Cannot create {}: allocation {} has {} pending cancellation "
                "requests. No cancellation records were changed.".format(
                    CONSTRAINT_NAME,
                    duplicate[0],
                    duplicate[1],
                )
            )

        schema_editor.execute(
            "ALTER TABLE {table} "
            "ADD COLUMN {pending_key} BIGINT "
            "GENERATED ALWAYS AS ("
            "CASE WHEN {status} = 'PENDING' "
            "THEN {allocation} ELSE NULL END"
            ") VIRTUAL, "
            "ADD UNIQUE INDEX {index} ({pending_key})".format(
                table=table_name,
                pending_key=column_name,
                status=status_column,
                allocation=allocation_column,
                index=index_name,
            )
        )
        return

    schema_editor.add_constraint(
        cancellation_model,
        models.UniqueConstraint(
            fields=("allocation",),
            condition=models.Q(status="PENDING"),
            name=CONSTRAINT_NAME,
        ),
    )


def remove_pending_cancellation_constraint(apps, schema_editor):
    cancellation_model = apps.get_model("rooms", "AllocationCancellation")
    connection = schema_editor.connection

    if connection.vendor == "mysql":
        quote_name = schema_editor.quote_name
        table_name = quote_name(cancellation_model._meta.db_table)
        column_name = quote_name(PENDING_KEY_COLUMN)
        index_name = quote_name(CONSTRAINT_NAME)
        schema_editor.execute(
            "ALTER TABLE {table} "
            "DROP INDEX {index}, "
            "DROP COLUMN {pending_key}".format(
                table=table_name,
                index=index_name,
                pending_key=column_name,
            )
        )
        return

    schema_editor.remove_constraint(
        cancellation_model,
        models.UniqueConstraint(
            fields=("allocation",),
            condition=models.Q(status="PENDING"),
            name=CONSTRAINT_NAME,
        ),
    )


class Migration(migrations.Migration):

    dependencies = [
        ("rooms", "0016_property_management_authorization_document_and_more"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunPython(
                    add_pending_cancellation_constraint,
                    remove_pending_cancellation_constraint,
                ),
            ],
            state_operations=[
                migrations.AddConstraint(
                    model_name="allocationcancellation",
                    constraint=models.UniqueConstraint(
                        fields=("allocation",),
                        condition=models.Q(status="PENDING"),
                        name=CONSTRAINT_NAME,
                    ),
                ),
            ],
        ),
    ]
