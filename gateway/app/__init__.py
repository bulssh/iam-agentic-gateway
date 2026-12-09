# Gateway IAM Application
__version__ = "1.0.0"

# Les reponses XML-RPC d'Odoo sont analysees avec un parseur durci
# (pas d'entites externes ni d'expansion exponentielle).
import defusedxml.xmlrpc as _defused_xmlrpc

_defused_xmlrpc.monkey_patch()
