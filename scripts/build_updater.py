"""Configure Sparkle only when a release feed has been explicitly selected."""


def configure_updater(info, public_key, feed_url):
    for name in ('SUFeedURL', 'SUPublicEDKey', 'SUEnableAutomaticChecks', 'SUAllowsAutomaticUpdates'):
        info.pop(name, None)
    feed_url = (feed_url or '').strip()
    if not feed_url:
        return
    if not public_key.is_file():
        raise RuntimeError('Generate the Sparkle signing key before configuring an update feed.')
    info.update(SUFeedURL=feed_url, SUPublicEDKey=public_key.read_text().strip(),
                SUEnableAutomaticChecks=False,
                # Sparkle's own schedule stays off (the launcher looks at the appcast itself), but
                # silent downloads must still be allowed for General settings' "Install updates automatically".
                SUAllowsAutomaticUpdates=True)
    info.setdefault('NSAppTransportSecurity', {})['NSAllowsLocalNetworking'] = True
