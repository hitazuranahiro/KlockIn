from asset.models import Asset, AssetAssignment, AssetServiceRequest


def _unassigned_items(asset, active_assignments):
    assigned_items = active_assignments.filter(asset_item_id__isnull=False)
    return asset.asset_items.exclude(pk__in=assigned_items.values("asset_item_id"))


def next_available_item(asset):
    """Select an available unit while the caller holds the asset's row lock."""
    active_assignments = AssetAssignment.objects.entire().filter(
        asset_id=asset, return_date__isnull=True
    )
    items = _unassigned_items(asset, active_assignments)
    available = items.filter(status="Available")
    legacy_count = active_assignments.filter(asset_item_id__isnull=True).count()
    if legacy_count:
        # Old assignments can have no unit recorded. Keep their stock reserved
        # when the old API also left the units marked available.
        marked_in_use = items.filter(status="In use").count()
        reserved = max(0, legacy_count - marked_in_use)
        return available[reserved : reserved + 1].first()
    return available.first()


def finalize_asset_return(assignment, *, disposition, returned_on, condition):
    """Record a return while the caller holds the assignment's row lock."""
    asset = Asset.objects.entire().select_for_update().get(pk=assignment.asset_id_id)
    item = assignment.asset_item_id
    if item is None:
        active_assignments = AssetAssignment.objects.entire().filter(
            asset_id=asset, return_date__isnull=True
        )
        items = _unassigned_items(asset, active_assignments)
        item = items.filter(status="In use").first()
        if item is None:
            item = items.filter(status="Available").first()

    assignment.return_date = returned_on
    assignment.return_status = disposition
    assignment.return_condition = condition
    assignment.return_request = False
    assignment.asset_item_id = item
    assignment.save()

    if item is not None:
        item.status = {
            "Healthy": "Available",
            "Minor damage": "Damaged",
            "Major damage": "Damaged",
            "Lost": "Lost",
        }[disposition]
        item.save()

    AssetServiceRequest.objects.filter(
        assignment_id=assignment, status__in=["Requested", "In Progress"]
    ).update(status="Returned")
