import json

import requests
from bs4 import BeautifulSoup
from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from klockin.config import logger
from klockin.decorators import login_required, permission_required
from klockin.http.response import HorillaRedirect
from recruitment.models import LinkedInAccount


@login_required
@permission_required("recruitment.update_linkedinaccount")
def update_isactive_linkedin(request, obj_id):
    """
    htmx function to update is active field in LinkedInAccount.
    Args:
    - is_active: Boolean value representing the state of LinkedInAccount,
    - obj_id: Id of LinkedInAccount object.
    """
    linkedin_account = LinkedInAccount.find(obj_id)
    if not linkedin_account:
        return HorillaRedirect(
            request, message=_("No LinkedIn Account found matching the query.")
        )

    is_active = request.POST.get("is_active")
    if is_active == "on":
        linkedin_account.is_active = True
        messages.success(request, _("LinkedIn Account activated successfully."))
    else:
        linkedin_account.is_active = False
        messages.success(request, _("LinkedIn Account deactivated successfully."))
    linkedin_account.save()

    return HttpResponse("<script>$('#reloadMessagesButton').click();</script>")


@login_required
@permission_required("recruitment.delete_linkedinaccount")
def delete_linkedin_account(request, pk, return_redirect=True):
    """
    Delete Linkedin account
    """
    try:
        if return_redirect:
            LinkedInAccount.objects.get(id=pk).delete()
            messages.success(request, _("LinkedIn data deleted"))
            return redirect(reverse("linkedin-setting-list"))
    except Exception as e:
        logger.error(e)
        messages.error(request, _("Something went wrong"))
    return HorillaRedirect(request)


@login_required
@permission_required("recruitment.view_linkedinaccount")
def validate_linkedin_token(request, pk):
    linkedin_account = LinkedInAccount.find(pk)
    if not linkedin_account:
        return HorillaRedirect(
            request, message=_("No LinkedIn Account found matching the query.")
        )

    access_token = linkedin_account.api_token
    url = "https://api.linkedin.com/v2/userinfo"
    headers = {"Authorization": f"Bearer {access_token}"}
    try:
        response = requests.get(url, headers=headers, timeout=30)
    except requests.RequestException:
        messages.error(request, _("LinkedIn did not respond. Try again later."))
    else:
        if response.status_code == 200:
            messages.success(request, _("LinkedIn connection verified."))
        else:
            messages.error(request, _("LinkedIn rejected the connection. Check the account token."))
    return HttpResponse("<script>$('#reloadMessagesButton').click();</script>")


def html_to_text(html):
    soup = BeautifulSoup(html, "html.parser")
    return "\n".join(
        p.get_text(strip=True)
        for p in soup.find_all(["p", "br"])
        if p.get_text(strip=True)
    )


def post_recruitment_in_linkedin(
    request, recruitment, linkedin_acc, feed_type="feed", group_id=None, *, previous_account=None
):
    if recruitment.linkedin_post_id and not delete_post(recruitment, account=previous_account):
        if previous_account is not None:
            recruitment.linkedin_account_id = previous_account
            recruitment.save(update_fields=["linkedin_account_id"])
        messages.warning(
            request,
            _("LinkedIn could not confirm removal of the previous post. Check LinkedIn before publishing again."),
        )
        return False

    site_url = request.build_absolute_uri("/")[:-1]  # Gets the base URL
    recruitment_url = (
        f"{site_url}/recruitment/application-form?recruitmentId={recruitment.id}"
    )

    payload_dict = {
        "author": f"urn:li:person:{linkedin_acc.sub_id}",
        "lifecycleState": "PUBLISHED",
        "specificContent": {
            "com.linkedin.ugc.ShareContent": {
                "shareCommentary": {"text": html_to_text(recruitment.description)},
                "shareMediaCategory": "ARTICLE",
                "media": [
                    {
                        "status": "READY",
                        "description": {"text": recruitment.description},
                        "originalUrl": recruitment_url,
                        "title": {"text": recruitment.title},
                        "thumbnails": [{"url": recruitment_url}],
                    }
                ],
            }
        },
        "visibility": {
            "com.linkedin.ugc.MemberNetworkVisibility": (
                "PUBLIC" if feed_type == "feed" else "CONTAINER"
            )
        },
    }

    if feed_type == "group" and group_id:
        payload_dict["containerEntity"] = f"urn:li:group:{group_id}"

    url = "https://api.linkedin.com/v2/ugcPosts"
    payload = json.dumps(payload_dict)
    headers = {
        "Authorization": f"Bearer {linkedin_acc.api_token}",
        "Content-Type": "application/json",
    }
    try:
        response = requests.post(url, headers=headers, data=payload, timeout=30)
    except requests.RequestException:
        messages.warning(
            request,
            _("LinkedIn did not confirm publishing. Check LinkedIn before trying again."),
        )
    else:
        if response.status_code == 201:
            try:
                data = response.json()
            except ValueError:
                data = {}
            post_id = data.get("id") if isinstance(data, dict) else None
            if post_id:
                recruitment.linkedin_post_id = post_id
                recruitment.save(update_fields=["linkedin_post_id"])
                messages.success(request, _("Recruitment published to LinkedIn."))
                return True
            messages.warning(
                request,
                _("LinkedIn did not return a post ID. Check LinkedIn before trying again."),
            )
        else:
            messages.warning(
                request,
                _("LinkedIn rejected publishing. Check the selected account and try again."),
            )

    recruitment.publish_in_linkedin = False
    recruitment.save(update_fields=["publish_in_linkedin", "linkedin_account_id", "linkedin_post_id"])
    return False


def delete_post(recruitment, *, account=None):
    """Delete recruitment post from LinkedIn"""
    linkedin_post_id = recruitment.linkedin_post_id
    if not linkedin_post_id:
        return True
    account = account or recruitment.linkedin_account_id
    if account is None:
        return False

    url = f"https://api.linkedin.com/v2/ugcPosts/{linkedin_post_id}"
    headers = {
        "Authorization": f"Bearer {account.api_token}",
        "Content-Type": "application/json",
    }

    try:
        response = requests.delete(url, headers=headers, timeout=30)
    except requests.RequestException:
        return False
    if response.status_code == 204:
        recruitment.linkedin_post_id = None
        recruitment.save(update_fields=["linkedin_post_id"])
        return True

    return False
