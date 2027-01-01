"""The accounts and the rights of Paperless. This text runs inside its container (`manage.py shell`), so only what Django and Paperless have
is used here. `REQUEST` is set by services/paperless.py; the answer is one line that starts with ANSWER."""
import json

from django.contrib.auth.models import Group, Permission, User
from documents.models import Correspondent, Document, DocumentType, SavedView, ShareLink, ShareLinkBundle, StoragePath, Tag, Workflow, WorkflowAction, WorkflowTrigger
from documents.tasks import bulk_update_documents
from guardian.shortcuts import assign_perm, get_perms, remove_perm
from rest_framework.authtoken.models import Token

REQUEST = globals().get('REQUEST') or {}
EVERYBODY, IT, OWN = 'everybody', 'it', 'melSanKel: '
WORK = ['document', 'tag', 'correspondent', 'documenttype', 'note', 'savedview']
SEE = ['storagepath', 'customfield', 'paperlesstask', 'user', 'group']  # the names of the people and groups, to share a document with them (B46)
MANAGE = ['storagepath', 'customfield']  # not the workflows: with one of them a person gets the documents of others (B38)


def permissions(models, verbs):
    return list(Permission.objects.filter(codename__in=[f'{verb}_{model}' for model in models for verb in verbs]))


def found_again(changed):
    """The search keeps its own note of who may see a document."""
    if changed:
        bulk_update_documents.delay(document_ids=sorted(changed))


def _name(group):
    return group + ' (group)' if group.casefold() in (EVERYBODY, IT) else group


def rules(groups):
    """The groups, who sees the scans, and the documents that are there already."""
    everybody, _ = Group.objects.get_or_create(name=EVERYBODY)
    everybody.permissions.set([*permissions(WORK, ['view', 'add', 'change', 'delete']), *permissions(SEE, ['view']), *permissions(['uisettings'], ['view', 'add', 'change'])])
    it, _ = Group.objects.get_or_create(name=IT)
    it.permissions.set(permissions(MANAGE, ['view', 'add', 'change', 'delete']))
    admin = User.objects.get(username=REQUEST['admin'])

    def workflow(name, order, kinds, trigger, action):
        found, _ = Workflow.objects.get_or_create(name=OWN + name, defaults={'order': order})
        for kind in kinds:
            if not found.triggers.filter(type=kind).exists():
                found.triggers.add(WorkflowTrigger.objects.create(type=kind, **trigger))
        if not found.actions.exists():
            found.actions.add(WorkflowAction.objects.create(type=WorkflowAction.WorkflowActionType.ASSIGNMENT, **action))
        return found.triggers.all(), found.actions.first()
    # A document without an owner is seen by everybody, so a scan belongs to the administrator from the start.
    kinds = WorkflowTrigger.WorkflowTriggerType
    workflow('scans', 900, [kinds.CONSUMPTION], {'sources': [str(WorkflowTrigger.DocumentSourceChoices.CONSUME_FOLDER.value)]}, {'assign_owner': admin})
    changed = set(Document.objects.filter(owner__isnull=True).values_list('pk', flat=True))
    Document.global_objects.filter(owner__isnull=True).update(owner=admin)
    for name, before in REQUEST.get('was', {}).items():
        for old in reversed([one for one in before if one.casefold() not in {other.casefold() for other in groups}]):
            for model, this, last in ((Group, _name(name), _name(old)), (Tag, name, old), (Workflow, OWN + name, OWN + old)):
                there = model.objects.filter(name=last).first()
                if there and not model.objects.filter(name=this).exists():
                    there.name = this
                    there.save()
    for name, level in groups.items():
        group, _ = Group.objects.get_or_create(name=_name(name))
        tag = Tag.objects.filter(name__iexact=name).first() or Tag.objects.create(name=name)
        # The tag of the group shares a document with it, from the scanner or put on later by a person (B46).
        triggers, action = workflow(name, 901, [kinds.DOCUMENT_ADDED, kinds.DOCUMENT_UPDATED], {}, {})
        for trigger in triggers:
            trigger.filter_has_tags.set([tag])
        action.assign_view_groups.set([group] if level != 'none' else [])
        action.assign_change_groups.set([group] if level in ('edit', 'manage') else [])
        for document in Document.objects.filter(tags=tag):
            has = set(get_perms(group, document))
            for right, wanted in (('view_document', level != 'none'), ('change_document', level in ('edit', 'manage'))):
                if wanted != (right in has):
                    (assign_perm if wanted else remove_perm)(right, group, document)
                    changed.add(document.pk)
    for old in Workflow.objects.filter(name__startswith=OWN).exclude(name__in=[OWN + name for name in ('scans', *groups)]):
        old.delete()
    found_again(changed)


def group_of(name):
    return Group.objects.get(name=_name(name))


def change(user, spec):
    first, _, last = spec['name'].partition(' ')
    user.first_name, user.last_name, user.email = first[:150], last[:150], spec['email']
    user.is_superuser = user.is_staff = 'owner' in spec['roles']  # an owner sees every document
    user.save()
    managed = {*REQUEST['groups'], *REQUEST['before']}
    keep = [group for group in user.groups.all() if group.name.removesuffix(' (group)') not in managed | {EVERYBODY, IT}]
    user.groups.set([*keep, Group.objects.get(name=EVERYBODY), *([Group.objects.get(name=IT)] if 'it' in spec['roles'] else []), *(group_of(name) for name in spec['groups'])])


def close(user):
    user.is_active = False
    user.save()
    Token.objects.filter(user=user).delete()
    for links in (ShareLink, ShareLinkBundle):  # addresses that open a document without a sign-in
        links.objects.filter(owner=user).delete()


def run():
    action, name = REQUEST['action'], REQUEST.get('user')
    if action == 'list':
        return {user.username: {'active': user.is_active, 'email': user.email, 'system': user.username == REQUEST['admin'] or user.username in ('consumer', 'AnonymousUser')} for user in User.objects.all()}
    if action == 'rules':
        return rules(REQUEST['groups'])
    if action == 'create':
        User.objects.create_user(name, email=REQUEST['spec']['email'], password=REQUEST['password'])
        return None
    user = User.objects.get(username=name)
    if action == 'open':
        user.is_active = True
        user.set_password(REQUEST['password'])
        user.save()
    elif action == 'change':
        change(user, REQUEST['spec'])
    elif action == 'close':
        close(user)
    elif action == 'delete':
        # Nothing stays without an owner, because everybody would see that.
        other = User.objects.get(username=REQUEST.get('to') or REQUEST['admin'])
        documents = list(Document.objects.filter(owner=user))
        Document.global_objects.filter(owner=user).update(owner=other)
        for model in (Tag, Correspondent, DocumentType, StoragePath, SavedView):
            model.objects.filter(owner=user).update(owner=other)
        if REQUEST.get('to'):
            found_again({document.pk for document in documents})
        else:
            for document in documents:
                document.refresh_from_db()
                document.delete()
        user.delete()
    return None


if REQUEST:
    print('\nANSWER ' + json.dumps(run()))
