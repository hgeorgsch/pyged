#-*- coding: utf-8 -*-

"""
Report auxiliaries: PAGE reference formatting, the term dictionary
for the Norwegian report language, and the bins that sort an
individual's child lines while narrating.
"""

class devnull():
   """
   A pseudo-list object, implementing the append() method, but
   does nothing, simply ignoring the data.
   """
   def append(self,*a):
      """ Ignore the appended item. """
      pass

class unsupport():
   """
   A pseudo-list object, similar to the devnull class.
   It implements the append() method, and will issue a warning
   whenever an object is appended, but otherwise ignore the data.
   """
   def append(self,e): 
      """ Warn about an unsupported tag and ignore it. """
      print("Warning! Unsupported tag.", e)

def formatPageElement( p ):
   """ Format one PAGE reference element ('page:17' becomes
   's. 17'; unknown qualifiers pass through with a space). """
   l = [ x.strip() for x in p.split(":") ]
   if len(l) == 1: return l[0]
   if len(l) != 2: raise Exception( "Malformed page reference (" + p + ")." )
   if l[0] == "page": return "s. " + l[1]
   elif l[0] == "number": return "nr. " + l[1]
   elif l[0] == "entry": return "oppslag " + l[1]
   elif l[0] == "list": return "liste " + l[1]
   elif l[0] == "street": return l[1]
   return l[0] + " " + l[1]
def formatPage( p ):
   """ Format a PAGE value as a list of display elements. """
   return [ formatPageElement(x) for x in p.split(",") ]

class IndiBins(dict):
   """ Bins sorting an individual's child lines by tag: events in
   document order, known tags in named bins, and ignored tags
   (CHAN, SEX, ...) discarded. """
   def add(self,e):
      """ Sort one child line into its tag's bin. """
      k = e.tag()
      if k in self: self[k].append(e)
      else: self[None].append(e)
   def __init__(self,ind=None):
      # Event records
      self[None] = []
      # Other records
      self["NAME"] = []
      self["NOTE"] = []
      self["OBJE"] = []
      self["SOUR"] = []
      self["FAMS"] = []
      self["FAMC"] = []
      self["ASSO"] = []
      # Unsupported records
      self["ALIA"] = unsupport()
      # Ignore records
      self["CHAN"] = devnull()
      self["ANCI"] = devnull()
      self["DESI"] = devnull()
      self["RESN"] = devnull()
      self["RIN"]  = devnull()
      self["RFN"]  = devnull()
      self["AFN"]  = devnull()
      self["REFN"] = devnull()
      self["SUBM"] = devnull()
      # ignored records (handled elsewhere)
      self["SEX"] = devnull()
      if ind != None:
         for e in ind.children_lines(): self.add(e)

dic_norsk = { "and" : "og", 
              "daughter" : "dotter til", 
              "son" : "son til", 
              "child" : "barn av", 
              "born" : u"fødd", 
              "died" : u"død", 
              "married" : "gift", 
              "with" : "med", 
              "associates" : "andre relevante personar", 
              "sources" : "kjelder", 
              "BIRT" : u"fødd", 
              "CHR" : u"døypt", 
              "BAPM" : u"døypt", 
              "CONF" : "konfirmert", 
              "GRAD" : "eksamen", 
              "OCCU" : "yrke", 
              "CENS" : "registrert i folketeljing", 
              "EMIG" : "utvandra", 
              "IMMI" : "innvandra", 
              "RESI" : u"busett", 
              "RETI" : u"pensjonert", 
              "DEAT" : u"død", 
              "BURI" : "gravlagd", 
              "PROB" : "skifte", 
              "PROP" : u"åtte", 
	    }
