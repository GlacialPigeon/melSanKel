"""Texts of the notices of What's Up Docker (45.2), shared by the channels in src/notifiers/."""
# They are JavaScript template literals that WUD fills in; they stay
# in `wud/notifications.env` (single quotes), so Compose does not change them.
CHANGE=('container.updateKind.localValue + " → " + container.updateKind.remoteValue'
             ' + " (" + (container.updateKind.semverDiff || container.updateKind.kind) + ")"')
# With the tag `latest` the tag says nothing: the two versions are what the images say about themselves, the same as in wud_api.
DIGEST=('!container.image?.version || !container.result?.version ? "A new build, without a version number"'
             ' : container.image.version === container.result.version ? container.image.version + ", rebuilt"'
             ' : container.image.version + " → " + container.result.version'
             ' + (["major", "minor", "patch"].includes(container.updateKind.semverDiff) ? " (" + container.updateKind.semverDiff + ")" : "")')
NAME='${container.displayName}'
ROLLBACK={
    'ROLLBACKTITLE':'${status === "failed" ? "Rollback failed: " : "Rolled back: "}${name}',
    'ROLLBACKBODY':'${status === "failed" ? "The rollback failed at step " + (error_step || "unknown") + ": " + (error_message || "") : "Back on " + (oldImageRef || "the previous image") + ". Reason: " + (reason || "unknown") + "."}'}
AVAILABLE={'SIMPLETITLE':'${container.updateKind.semverDiff === "major" ? "Major update available: " : "Update available: "}'+NAME}
UPDATED={'SUCCESSTITLE':'Updated: '+NAME,'SUCCESSBODY':NAME+' was updated and is running.'}
FAILED={'FAILURETITLE':'Update failed: '+NAME,'FAILUREBODY':'${error}'}


def available_body(domain, bot, verified):
    """An update that is available, one thing per line: the versions, what a major one can need, and where to start it. `bot`:
    the bot can start it too, and a tap on its command shows the buttons (5.7). `verified`: pinned versions, so the tag says
    which one it is. WUD fills it in as a JavaScript template literal, so `\\n` is a new line; a real one is not possible in the file."""
    change = CHANGE if verified else 'container.updateKind.kind !== "digest" ? ' + CHANGE + ' : ' + DIGEST
    return ('${' + change + '}'
            '${container.updateKind.semverDiff === "major" ? "\\nIt can need something done by hand."'
            ' + (container.changelogUrl ? " Read first: " + container.changelogUrl : "") : ""}'
            + ('\\nUpdate it in Telegram: /update\\nOr in the browser: ' if bot else '\\nUpdate it in the browser: ') + 'https://wud.' + domain)
