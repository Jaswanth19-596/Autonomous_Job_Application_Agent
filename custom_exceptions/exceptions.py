
# Agent Exceptions

class AgentError(Exception):
    pass

class StructuredOutputError(AgentError):
    pass



# Message Broker Exceptions
class MessageBrokerError(Exception):
    pass

class MessageBrokerPublishingError(MessageBrokerError):
    pass

class MessageBrokerConnectionError(MessageBrokerError):
    pass

class MessageBrokerConsumingError(MessageBrokerError):
    pass
