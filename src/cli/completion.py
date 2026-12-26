"""The hidden command behind the tab completion (7.7)."""
import sys
import cli.registry as registry
import cli.base as base

def _setup(q):
    q.add_argument('words', nargs='*')

@registry.command('complete', setup=_setup, internal=True, runtime=False)
def _complete(a):
    """Print the words that can follow what is typed; never an error, never a traceback."""
    try:
        import completion
        import cli.main as main
        parser,_=main.build_parser()
        words=list(a.words)
        topics=[registry.topic_of(title) for title,_rows in registry.help_sections(advanced=True)]
        found=completion.candidates(parser,words,completion.slugs(base.ROOT),topics)
    except Exception:  # a failing completion shows nothing
        return
    sys.stdout.write(''.join(word+'\n' for word in found))
