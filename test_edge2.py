from google.adk.workflow import Workflow

def a(): pass
def b(): pass

Workflow(name='test', edges=[('START', a), (a, {'route': b})])
