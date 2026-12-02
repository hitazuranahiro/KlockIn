from datetime import date

from django.db import transaction
from django.http import QueryDict
from django.utils.decorators import method_decorator
from django.utils.translation import gettext_lazy as _
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from asset.filters import AssetFilter
from asset.inventory import finalize_asset_return, next_available_item
from asset.models import *
from base.methods import filtersubordinates
from klockin_api.api_methods.base.methods import reject_reason_from
from klockin_api.api_methods.base.pagination import HorillaPageNumberPagination

from ...api_decorators.base.decorators import permission_required
from ...api_filters.asset.filters import AssetCategoryFilter
from ...api_serializers.asset.serializers import *


class AssetAPIView(APIView):
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = AssetFilter
    queryset = Asset.objects.none()  # For drf-yasg schema generation

    def get_asset(self, pk):
        try:
            return Asset.objects.get(pk=pk)
        except Asset.DoesNotExist as e:
            raise serializers.ValidationError(e)

    def get(self, request, pk=None):
        if pk:
            asset = self.get_asset(pk)
            serializer = AssetSerializer(asset)
            return Response(serializer.data)
        paginator = HorillaPageNumberPagination()
        queryset = Asset.objects.all()
        filterset = self.filterset_class(request.GET, queryset=queryset)
        page = paginator.paginate_queryset(filterset.qs, request)
        serializer = AssetGetAllSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @method_decorator(permission_required("asset.add_asset"))
    def post(self, request):
        serializer = AssetSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @method_decorator(permission_required("asset.change_asset"))
    def put(self, request, pk):
        asset = self.get_asset(pk)
        serializer = AssetSerializer(asset, data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @method_decorator(permission_required("asset.delete_asset"))
    def delete(self, request, pk):
        asset = self.get_asset(pk)
        asset.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class AssetCategoryAPIView(APIView):
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = AssetCategoryFilter
    queryset = AssetCategory.objects.none()  # For drf-yasg schema generation

    def get_asset_category(self, pk):
        try:
            return AssetCategory.objects.get(pk=pk)
        except AssetCategory.DoesNotExist as e:
            raise serializers.ValidationError(e)

    def get(self, request, pk=None):
        if pk:
            asset_category = self.get_asset_category(pk)
            serializer = AssetCategorySerializer(asset_category)
            return Response(serializer.data)
        paginator = HorillaPageNumberPagination()
        queryset = AssetCategory.objects.all()
        filterset = self.filterset_class(request.GET, queryset=queryset)
        page = paginator.paginate_queryset(filterset.qs, request)
        serializer = AssetCategorySerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @method_decorator(permission_required("asset.add_assetcategory"))
    def post(self, request):
        serializer = AssetCategorySerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @method_decorator(permission_required("asset.change_assetcategory"))
    def put(self, request, pk):
        asset_category = self.get_asset_category(pk)
        serializer = AssetCategorySerializer(asset_category, data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @method_decorator(permission_required("asset.delete_assetcategory"))
    def delete(self, request, pk):
        asset_category = self.get_asset_category(pk)
        asset_category.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class AssetLotAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get_asset_lot(self, pk):
        try:
            return AssetLot.objects.get(pk=pk)
        except AssetLot.DoesNotExist as e:
            raise serializers.ValidationError(e)

    def get(self, request, pk=None):
        if pk:
            asset_lot = self.get_asset_lot(pk)
            serializer = AssetLotSerializer(asset_lot)
            return Response(serializer.data)
        paginator = HorillaPageNumberPagination()
        assets = AssetLot.objects.all()
        page = paginator.paginate_queryset(assets, request)
        serializer = AssetLotSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @method_decorator(permission_required("asset.add_assetlot"))
    def post(self, request):
        serializer = AssetLotSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @method_decorator(permission_required("asset.change_assetlot"))
    def put(self, request, pk):
        asset_lot = self.get_asset_lot(pk)
        serializer = AssetLotSerializer(asset_lot, data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @method_decorator(permission_required("asset.delete_assetlot"))
    def delete(self, request, pk):
        asset_lot = self.get_asset_lot(pk)
        asset_lot.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class AssetAllocationAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get_asset_assignment(self, pk):
        try:
            return AssetAssignment.objects.get(pk=pk)
        except AssetAssignment.DoesNotExist as e:
            raise serializers.ValidationError(e)

    def get(self, request, pk=None):
        if pk:
            asset_assignment = self.get_asset_assignment(pk)
            serializer = AssetAssignmentGetSerializer(asset_assignment)
            return Response(serializer.data)
        paginator = HorillaPageNumberPagination()
        assets = AssetAssignment.objects.all()
        page = paginator.paginate_queryset(assets, request)
        serializer = AssetAssignmentGetSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @method_decorator(permission_required("asset.add_assetassignment"))
    def post(self, request):
        serializer = AssetAssignmentSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @method_decorator(permission_required("asset.change_assetassignment"))
    def put(self, request, pk):
        asset_assignment = self.get_asset_assignment(pk)
        serializer = AssetAssignmentSerializer(asset_assignment, data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @method_decorator(permission_required("asset.delete_assetassignment"))
    def delete(self, request, pk):
        asset_assignment = self.get_asset_assignment(pk)
        asset_assignment.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class AssetRequestAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get_asset_request(self, pk):
        try:
            return AssetRequest.objects.get(pk=pk)
        except AssetRequest.DoesNotExist as e:
            raise serializers.ValidationError(e)

    def get(self, request, pk=None):
        # Every request to any authenticated user, regardless of role, used
        # to come back here -- a line manager's own team's requests are
        # exactly as visible as everyone else's. Scoped the same way
        # reimbursements are: full visibility for an asset.view_assetrequest
        # holder, own-and-subordinates' requests otherwise.
        if pk:
            asset_request = filtersubordinates(
                request,
                AssetRequest.objects.filter(pk=pk),
                "asset.view_assetrequest",
                field="requested_employee_id",
            ).first()
            if asset_request is None:
                return Response({"error": _("AssetRequest not found")}, status=404)
            serializer = AssetRequestGetSerializer(asset_request)
            return Response(serializer.data)
        paginator = HorillaPageNumberPagination()
        assets = filtersubordinates(
            request,
            AssetRequest.objects.all(),
            "asset.view_assetrequest",
            field="requested_employee_id",
        ).order_by("-id")
        page = paginator.paginate_queryset(assets, request)
        serializer = AssetRequestGetSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    def post(self, request):
        data = request.data
        if isinstance(data, QueryDict):
            data = data.dict()
        if not request.user.has_perm("asset.add_assetrequest"):
            data["requested_employee_id"] = request.user.employee_get.id
        serializer = AssetRequestSerializer(data=data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @method_decorator(permission_required("asset.change_assetrequest"))
    def put(self, request, pk):
        asset_request = self.get_asset_request(pk)
        serializer = AssetRequestSerializer(asset_request, data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @method_decorator(permission_required("asset.delete_assetrequest"))
    def delete(self, request, pk):
        asset_request = self.get_asset_request(pk)
        asset_request.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


def _manages_requester(employee, asset_request):
    """
    Same idea as ``base.methods.check_manager``, which this codebase already
    has three same-named copies of -- none of them usable here without
    changing a widely shared signature, since ``AssetRequest`` names its
    employee field ``requested_employee_id``, not ``employee_id``. A small
    local helper is the safer diff than touching a function with 20+ callers.
    """
    try:
        return (
            asset_request.requested_employee_id.employee_work_info.reporting_manager_id
            == employee
        )
    except Exception:
        return False


def _locked_asset_request(pk):
    scoped_request = AssetRequest.objects.filter(pk=pk)
    try:
        return AssetRequest.objects.entire().select_for_update().get(
            pk__in=scoped_request.values("pk")
        )
    except AssetRequest.DoesNotExist as e:
        raise serializers.ValidationError(e) from e


class AssetRejectAPIView(APIView):
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def put(self, request, pk):
        asset_request = _locked_asset_request(pk)
        employee = request.user.employee_get

        # A reporting manager may now reject their own report's asset
        # request -- but never their own, and picking a specific unit to
        # hand out stays with asset.add_assetassignment holders (see
        # AssetApproveAPIView, unchanged).
        if asset_request.requested_employee_id == employee:
            return Response(
                {"error": _("You cannot reject your own request.")}, status=403
            )
        if not (
            request.user.has_perm("asset.add_assetassignment")
            or _manages_requester(employee, asset_request)
        ):
            return Response({"error": _("You don't have permission")}, status=403)

        if asset_request.asset_request_status == "Requested":
            asset_request.asset_request_status = "Rejected"
            asset_request.save()
            reason = reject_reason_from(request)
            if reason:
                AssetRequestComment.objects.create(
                    request_id=asset_request,
                    employee_id=employee,
                    comment=reason,
                )
            return Response(status=204)
        raise serializers.ValidationError({"error": _("Access Denied..")})


class AssetApproveAPIView(APIView):
    permission_classes = [IsAuthenticated]

    @method_decorator(permission_required("asset.add_assetassignment"))
    @transaction.atomic
    def put(self, request, pk):
        asset_request = _locked_asset_request(pk)
        if asset_request.asset_request_status != "Requested":
            raise serializers.ValidationError({"error": _("Access Denied..")})

        data = request.data
        if isinstance(data, QueryDict):
            data = data.dict()
        data["assigned_to_employee_id"] = asset_request.requested_employee_id_id
        data["assigned_by_employee_id"] = request.user.employee_get.id
        serializer = AssetApproveSerializer(
            data=data, context={"asset_request": asset_request}
        )
        serializer.is_valid(raise_exception=True)

        selected_asset = serializer.validated_data["asset_id"]
        try:
            asset = Asset.objects.entire().select_for_update().get(pk=selected_asset.pk)
        except Asset.DoesNotExist as e:
            raise serializers.ValidationError({"asset_id": _("Invalid asset.")}) from e
        if asset.asset_category_id_id != asset_request.asset_category_id_id:
            raise serializers.ValidationError({"asset_id": _("Invalid asset.")})
        item = (
            None
            if asset.is_expired or asset.quantity < 1
            else next_available_item(asset)
        )
        if item is None:
            return Response(
                {"error": _("No units of this asset are available to assign.")},
                status=status.HTTP_409_CONFLICT,
            )

        serializer.save(asset_id=asset, asset_item_id=item)
        item.status = "In use"
        item.save()
        asset_request.asset_request_status = "Approved"
        asset_request.save()
        return Response(status=200)


class AssetReturnAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get_asset_assignment(self, pk):
        scoped_assignment = AssetAssignment.objects.filter(pk=pk)
        try:
            return AssetAssignment.objects.entire().select_for_update().get(
                pk__in=scoped_assignment.values("pk")
            )
        except AssetAssignment.DoesNotExist as e:
            raise serializers.ValidationError(e) from e

    @transaction.atomic
    def put(self, request, pk):
        asset_assignment = self.get_asset_assignment(pk)
        if request.user.has_perm("asset.change_assetassignment"):
            serializer = AssetReturnSerializer(
                instance=asset_assignment, data=request.data
            )
            if serializer.is_valid():
                finalize_asset_return(
                    asset_assignment,
                    disposition=serializer.validated_data["return_status"],
                    returned_on=date.today(),
                    condition=serializer.validated_data.get(
                        "return_condition", asset_assignment.return_condition
                    ),
                )
                images = [
                    ReturnImages.objects.create(image=image)
                    for image in request.FILES.getlist("image")
                ]
                asset_assignment.return_images.set(images)
                return Response(status=200)
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        else:
            AssetAssignment.objects.filter(id=pk).update(return_request=True)
            return Response(status=200)
