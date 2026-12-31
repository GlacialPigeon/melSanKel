"""Why an image could not be downloaded, in words that help: Docker Hub allows only so many downloads in some hours."""
import re

LIMIT = 'Docker Hub allows no more downloads right now. Try again in a few hours.'
_LIMIT = re.compile(r'toomanyrequests|pull rate limit|too many requests', re.IGNORECASE)


def limited(said: str) -> bool:
    return bool(_LIMIT.search(said or ''))


def sentence(said: str) -> str:
    """What stands after `cannot be downloaded: IMAGE. `"""
    if limited(said):
        return LIMIT
    last = next((line.strip() for line in reversed((said or '').splitlines()) if line.strip()), '')
    return (f'Docker said: {last[:200].rstrip(".")}. ' if last else '') + 'Check the internet connection, then try again.'
