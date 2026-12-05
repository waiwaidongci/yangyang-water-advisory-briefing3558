"""Bind operations for the CLI and HTTP entry points."""

from . import notices, jurisdictions, geographic_search, customer_briefings, bulletin_dispatch


def configure(db):
    notices.configure(db)
    jurisdictions.configure(db)
    customer_briefings.configure(db)
    bulletin_dispatch.configure(db)


ACTIONS = {
    "publish-source": notices.publish,
    "withdraw-source": notices.withdraw,
    "source-history": notices.history,
    "grant-desk": jurisdictions.grant,
    "desk-access": jurisdictions.inspect,
    "block-desk": jurisdictions.freeze,
    "desk-history": jurisdictions.history,
    "desk-version-status": jurisdictions.version_status,
    "preview-grant": jurisdictions.preview_change,
    "lookup-advisories": geographic_search.search,
    "explain-lookup-advisories": geographic_search.search_explain,
    "build-address-briefing": customer_briefings.build,
    "read-answer": customer_briefings.read,
    "answer-metadata": customer_briefings.metadata,
    "answer-diff": customer_briefings.diff,
    "confirm-answer-digest": customer_briefings.confirm_digest,
    "queue-delivery": bulletin_dispatch.enqueue,
    "preview-delivery": bulletin_dispatch.preview,
    "acknowledge-delivery": bulletin_dispatch.acknowledge,
    "cancel-delivery": bulletin_dispatch.cancel,
    "delivery-history": bulletin_dispatch.history,
    "reconcile-deliveries": bulletin_dispatch.reconcile,
}

# Permission checks and publication invalidation always use live state.
REPLAY_ACTIONS = {"publish-source", "withdraw-source", "grant-desk", "block-desk"}
