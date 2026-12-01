"""Project model fields that preserve existing database relationships."""

from django.db import models


class ManyToManyWithColumns(models.ManyToManyField):
    """Name the columns on an implicit join table without changing its API.

    The table remains Django-managed and auto-created, preserving permissions
    forms and the related manager's conflict-safe inserts. The mapping names
    the generated through fields before Django resolves their SQL columns.
    """

    def __init__(self, *args, through_columns, **kwargs):
        self.through_columns = through_columns
        super().__init__(*args, **kwargs)

    def deconstruct(self):
        name, path, args, kwargs = super().deconstruct()
        kwargs["through_columns"] = self.through_columns
        return name, path, args, kwargs

    def contribute_to_class(self, cls, name, **kwargs):
        super().contribute_to_class(cls, name, **kwargs)
        if cls._meta.abstract or cls._meta.swapped:
            return

        through = self.remote_field.through
        for field_name, column in self.through_columns.items():
            field = through._meta.get_field(field_name)
            field.db_column = column
            field.set_attributes_from_name(field_name)
