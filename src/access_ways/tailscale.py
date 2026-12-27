"""Access from outside with Tailscale: every device that is signed in to the same account reaches all services.

The steps are scripts/access-tailscale.sh: the package, the sign-in, the route to this server, and Split DNS when the devices need it."""
ID = 'tailscale'
LABEL = 'Tailscale'
ORDER = 20
NOTE = ('Private, for all services. Every device needs the Tailscale app.\n'
        'The free plan is not for business use.')
ACCOUNT = 'Tailscale'
MANUAL_STEP = 'the sign-in to Tailscale and the approval of the route'
STEP_NOTE = 'About 3 minutes. You sign in to Tailscale and change two settings in the browser.'
SECURITY = ('Your devices with Tailscale reach this server', 'your services work also when you are not at home',
            'Who can sign in to your Tailscale account reaches all services')
LINK = ('Tailscale Admin', 'tailscale', 'https://login.tailscale.com/admin/machines')
