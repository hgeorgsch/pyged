#-*- coding: utf-8 -*-
# $Id: report.py 768 2011-08-01 19:09:45Z georg $

"""
Report generators for GEDCOM files.  The implementation uses the
builder pattern with the slight modification that the builder outputs
directly to file and provides no get_result() method.

The Report class is the Director and is associated with a Gedcom object
(document) and a Builder object upon instantiation.  Different Director
methods provide different kinds of reports.

The Builder class is an abstract Builder, included primarily to serve as
a template for Concrete Builders.
"""

__all__ = [ "Report", "Builder" ]
from . import date 
from pyged.gedcom.errors import * 
from pyged.gedcom.events import Event
from pyged.gedcom.records import parse_name
from .aux import *

from queue import Queue

class Report(object):
   """
   The Director of the report generator: walks a Gedcom object
   and narrates it through a Builder (the abstract Builder below;
   report.tex provides the LaTeX implementation).  The report
   language is defined by a term dictionary, dic_norsk by default.
   """

   __indicontext = True

   def __init__(self,file,builder=None,dic=dic_norsk,history=None):
      """
      Instantiate a report.

      :param Gedcom file:  :class:`Gedcom` object containing the family tree
      :param Builder builder:  The Builder object producing output
      :param dict dic:  The dictionary defining the output language
      :param dict history:  Shared report history for multi-file
         reports (#3): pass the same dict to every Report writing
         one book, and individuals already reported in an earlier
         file are cross-referenced (a hyperlinked repeat header)
         instead of being re-reported in full.  The default
         (None) gives the report a private history as before.
      """
      self.__file = file
      self.__history = history if history != None else {}
      self.__reflist = set()
      self.__context = []
      if builder == None: self._builder = Builder()
      else: self._builder = builder
      self._dic = dic
   def setbuilder(self,builder=None,dic=None):
      """Change builder.

      This is useful if the report should be split between several
      files while allowing cross-referencing between them.
      """
      self.__context = []
      if builder == None: self._builder = Builder()
      else: self._builder = builder
      if dic != None: self._dic = dic

   def history_add(self,ind,no):
      """
      Record the given individual ind as included in the report
      under Entry no.  The history value is (no, file): the entry
      number and the basename of the output file whose builder
      reported it - the file name lets later files in a shared-
      history book tell same-file repeats from cross-file ones.
      """
      key = ind.xref()
      refno = self.__history.get( key )
      if refno == None:
          self.__history[key] = (no,
                                 getattr(self._builder,"basename",None))
      return self.__history[key] 

   # String formatting

   def formatplace(self,plac):
      """
      Format the given place plac, specified as a list of strings,
      and return a single string for printout.  No text is actually
      printed from this method.  If the place name is missing, 
      an empty string is returned.
      """
      # For a missing place, plac could be either None, "", or [].
      # The following conditional captures all of them, returning
      # an empty string for a missing place.
      if not plac: return ""
      return " " + plac.text(prep=True,local=self.__context)
      #return u" på " + ", ".join(plac)

   # Output production methods

   def indireport(self,reflist,header=None,abstract=None):
      """Report on selected individuals.

      Keyword parameters
      ------------------
      :param list reflist: List of xref keys for the individuals to report
      :param list header: Title for the report
      :param list abstract: Abstract for the report
      """
      q = Queue()
      i = 1
      for ref in reflist:
         ind = self.__file.get( ref )
         assert ind != None
         q.put( ( 1, i, ind ) )
         self.history_add(ind,i)
         i += 1
      if header == None:
         header = "Stamtavle for %s %s" % ind.name()
      # Abstract
      self._builder.preamble( header )
      if abstract != None:
        self._builder.put_abstract_s( )
        self._builder.put( abstract )
        self._builder.put_abstract_e( )
      # Main loop
      pgen = 0
      while not q.empty():
         (cgen, no, ind ) = q.get(False)
         self.history_add(ind,no)
         self.individual(ind=ind,number=no)
      # Tail matter
      self.make_reflist()
      self._builder.postamble()
   def swordline(self,ref,mgen=12,header=None,abstract=None):
      "Generate a sword line listing."
      q = Queue()
      ind = self.__file.get( ref )
      if header == None:
         header = u"Sverdlina åt %s %s" % ind.name()
      self._builder.preamble( header )
      if abstract != None:
        self._builder.put_abstract_s( )
        self._builder.put( abstract )
        self._builder.put_abstract_e( )
      assert ind != None
      q.put( ( 1, 1, ind ) )
      self.history_add(ind,1)
      pgen = 0
      while not q.empty():
         (cgen, no, ind ) = q.get(False)
         if cgen < mgen:
           f = ind.father()
           if f != None: 
              q.put( ( cgen+1, no+1, f ) )
              self.history_add(f,no+1)
         self.individual(ind=ind,number=no)
      self.make_reflist()
      self._builder.postamble()
   def stamtavle(self,ref,mgen=12,header=None,abstract=None):
      "Generate a detailed ahnentafel report."
      q = Queue()
      ind = self.__file.get( ref )
      if header == None:
         header = "Stamtavle for %s %s" % ind.name()
      self._builder.preamble( header )
      if abstract != None:
        self._builder.put_abstract_s( )
        self._builder.put( abstract )
        self._builder.put_abstract_e( )
      assert ind != None
      q.put( ( 1, 1, ind ) )
      self.history_add(ind,1)
      pgen = 0
      while not q.empty():
         (cgen, no, ind ) = q.get(False)
         if pgen < cgen:
            self._builder.put_shead( "Generasjon " + str(cgen) )
            pgen = cgen
         if cgen < mgen:
           f = ind.father()
           if f != None: 
              q.put( ( cgen+1, 2*no, f ) )
              self.history_add(f,2*no)
           m = ind.mother()
           if m != None: 
              q.put( ( cgen+1, 2*no + 1, m ) )
              self.history_add(m,2*no + 1)
         self.individual(ind=ind,number=no)
      self.make_reflist()
      self._builder.postamble()
   def descendants(self,ref,mgen=12,header=None,abstract=None):
      "Generate a detailed report of descendants of the given individual."
      # Setup
      q = Queue()
      ind = self.__file.get( ref )
      assert ind != None, "Root person not found."
      q.put( ( 1, 1, ind ) )
      cno = 1
      self.history_add(ind,1)
      pgen = 0
      # Header and abstract
      if header == None:
         header = u"Etterkomarane åt %s %s" % ind.name()
      self._builder.preamble( header )
      if abstract != None:
        self._builder.put_abstract_s( )
        self._builder.put( abstract )
        self._builder.put_abstract_e( )
      # Main loop
      while not q.empty():
         (cgen, no, ind ) = q.get(False)
         if pgen < cgen:
            self._builder.put_shead( "Generasjon " + str(cgen) )
            pgen = cgen
         # cno = no
         for c in ind.children():
            if c.children_count() == 0: continue
            cno += 1
            if cgen < mgen:
               q.put( ( cgen+1, cno, c ) )
            self.history_add(c,cno)
         self.individual(ind=ind,number=no)
      # Tail matter
      self.make_reflist()
      self._builder.postamble()
   def make_reflist(self):
      """Emit the BibTeX entry of every source cited in the
      report, so the bibliography covers exactly what is cited."""
      for s in self.__reflist:
         if s == None:
            print(self)
            print(self.__reflist)
            raise Exception( "None occurs in reference list." )
         self._builder.put_bib( s )
      return

   def event(self,ind,event):
      """Narrate one event of an individual: its type, date and
      place, citations, notes and media."""
      # text TYPE/event CAUS AGE ved AGNC, DATE på/i PLAC
      # NOTE/SOUR/OBJE
      tag    = event.tag()
      val    = event.value()
      type   = event.children_single_tag("TYPE")
      if type != None: type   = type.value()
      gender = ind.sex()
      # TYPE/event
      agncprep = u"ved"
      if tag == "EVEN":
         if type != None:
             self._builder.put( type )
             if val != None: self._builder.put( " (" + val + ")" )
         elif val != None:
             self._builder.put( val )
         else:
             self._builder.put( "EVEN" )
      elif tag == "FACT":
         if type != None:
             self._builder.put( type )
             if val != None: self._builder.put( " (" + val + ")" )
         elif val != None:
             self._builder.put( val )
         else:
             self._builder.put( "FACT" )
      elif tag == "PROP":
         tx = self._dic.get(tag,tag)
         self._builder.put( tx )
         self._builder.put( val )
      elif tag == "EDUC":
         self._builder.put( val )
      elif tag == "GRAD":
         assert not val
         self._builder.put( type )
         agncprep = u"frå"
      elif tag == "TITL":
         self._builder.put( val )
      elif tag == "OCCU":
         self._builder.put( val )
      else:
         if tag == "DEAT": self._builder.put_dagger()
         else:
            tx = self._dic.get(tag,tag)
            self._builder.put( tx )
         if type != None: self._builder.put( "(" + type + ")" )
      self._builder.put( " " )
      # CAUS
      c = event.children_single_tag("CAUS")
      if c != None: self._builder.put( "av " + c.value() )
      # AGE
      c = event.children_single_tag("AGE")
      if c != None: self._builder.put( "(" + c.value() + ")" )
      # AGNC
      c = event.children_single_tag("AGNC")
      if c != None:
         self._builder.put( agncprep + " " + c.value() )
      # DATE/PLAC:
      (d,p) = event.dateplace()
      if d: self._builder.put( date.formatdate( d ) )
      # if not ( d or p ): self._builder.put( " " )
      if p: self._builder.put( self.formatplace( p ) )
      self._builder.end_sentence()
      # NOTE/SOUR
      noteq = []
      for n in event.children_tags("NOTE"):
         if n.note_type() == "prose":
            noteq.append(n)
         else:
            self._builder.put(n.gettext())
            for s in n.sources(): self.citation(s)
      # TODO distinguish between different kinds of notes.
      for n in event.children_tags("SOUR"):
         self.citation( n,footnotequote=True )
      self._builder.end_sentence( )
      if noteq:
         self._builder.end_period( )
         for n in noteq:
            self._builder.put(n.gettext())
            for s in n.sources(): self.citation(s)
         self._builder.end_period("")
         
      # TODO clean up presentation of sources
      # OBJE
      for obj in event.children_tags("OBJE"):
          if not obj.get_use(): continue
          self._builder.put_image(obj)
      # Finalise

   def associate(self,node):
      """
      Process a source citation structure and produce appropriate
      report output.
      """
      assert node.tag() == "ASSO"
      ind = node._record
      t = node._type

      (fn,sn) = ind.name()
      ref = self.__history.get(ind.xref())
      self._builder.put_name(fn,sn,ind.xref(),
                             ref[0] if ref != None else None)

      if t: self._builder.put( "(" + t + ")" )
      self._builder.end_period()

      for n in node.children_tags("NOTE"):
         self._builder.put(n.gettext())
         for s in n.sources(): self.citation(s)
         self._builder.end_paragraph()

   def citation(self,node,footnotequote=False):
      """
      Process a source citation structure and produce appropriate
      report output.
      """
      assert node.tag() == "SOUR"
      val = node.value()
      media = node.children_tags("OBJE")
      notes = node.children_tags("NOTE")
      if valid_pointer(val): 
         source = self.__file.get(val)
         if source == None:
            print(node.gedcom())
            raise Exception( "Source was not found." )
         page = node.children_single_tag("PAGE")
         if page != None: 
             pl = formatPage( page.value() )
         else:
             pl = []
         ml = node.children_tags("OBJE")
         ml = filter( lambda x : x, [ x.get_url() for x in ml ] )
         data = node.children_single_tag("DATA")
         if data != None: quotes = data.children_tags("TEXT")
         else: quotes = None
         self.__reflist.add( source )
         if footnotequote:
             self._builder.put_cite( val, pl, ml, fq=quotes )
         else:
             self._builder.put_cite( val, pl, ml, quot=quotes )
         # TODO: handle notes and quotes
      else:
         if node.is_empty():
            print("Warning!  Empty source citation")
            return
         else:
            print(node.gedcom())
            raise NotImplementedError( "Only source records are supported.")
            quotes = node.children_tags("TEXT")

   def simplename(self,node):
      """Narrate a person's name in passing (small caps surname);
      persons already reported are cross-referenced instead."""
      (f,s) = node.name()
      ref = self.__history.get( node.xref() )
      self._builder.put_name(f,s,node.xref(),
                             ref[0] if ref != None else None)
      if ref != None: return
      by = node.birth_year()
      dy = node.death_year()
      if not (by is None and dy is None): return
      r = "("
      if not by is None: r +=str(by)
      r += "--" 
      if not dy is None: r += str(dy) 
      self._builder.put( r + ")" )

   def parents(self,node):
      """Narrate an individual's parents ('son til X og Y')."""
      father = node.father()
      mother = node.mother()
      if father == None and mother == None: return
      if node.sex() == "M": key = "son"
      elif node.sex() == "F": key = "daughter"
      else: key = "child"
      self._builder.put( " "+self._dic.get(key)+" " )
      if father != None:
         father = self.simplename(father)
         if mother != None: self._builder.put( " "+self._dic["and"]+" " )
      if mother != None:
         mother = self.simplename(mother)

   def spouse(self,fam,ind,short=False):
      """Narrate a person's spouse: marriage date/place with
      citations, the spouse's name, media, and family sources.
      The wording distinguishes marriage, cohabitation and
      unknown-partner cases."""
      marr = fam.marriage()
      # Different cases.
      # 1.  Spouse and children.
      #     Gift med ... Born:
      #     Hadde born med ... (:)
      # 2.  Spouse with no children
      #     Gift med ... 
      #     Hadde eit forhold til ...
      # 3.  Married with children, unknown spouse.
      #     Gift (...) Born:
      # 4.  Married w/o children, unknown spouse.
      #     Gift (...) Born:
      # 5.  Children.  Unknown partner.
      #     Born:
      # 6.  One-person family with non-marriage events only.
      #     Family.
      # 7.  One-person family with no information.  Error?
      #     -
      #     print error/warning
      # (1) Gift dato (etc)
      if marr == None:
          if ind != None:
             if fam.children_count() > 0:
               self._builder.put( "Hadde barn med " )
             else:
               self._builder.put( "Sambuar med " )
      else:
        (d,p) = marr.dateplace()
        if not (d or p):
          self._builder.put( self._dic["married"] + " " )
        else:
          self._builder.put( self._dic["married"] + " " )
          self._builder.put( date.formatdate(d) )
          if d != None and p != None: self._builder.put( " " )
          self._builder.put( self.formatplace(p) )
        for cit in marr.children_tags("SOUR"):
           self.citation(cit,footnotequote=True)
      # (2) Spouse name (and details)
      if ind != None:
        self._builder.put( " " + self._dic["with"] + " " )
        (fn,sn) = ind.name()
        ref = self.__history.get(ind.xref())
        self._builder.put_name(fn,sn,ind.xref(),
                               ref[0] if ref != None else None)
        if ref != None and short: 
            self._builder.end_period()
            return
      self._builder.end_period()
      # (3) Images
      for obj in fam.children_tags("OBJE"):
          if not obj.get_use(): continue
          self._builder.put_image(obj)
      # (4) Family sources
      for cit in fam.children_tags("SOUR"):
         self.citation(cit)
      self._builder.put(" ")
      # (5) Family events
      # TODO: Family events

   def child(self,ind):
      """Narrate one child of a family (name plus birth/death
      years; children with their own entry are cross-referenced)."""
      assert ind.tag() == "INDI"
      # (1) NAME
      key = ind.xref()
      ref = self.__history.get(key)
      (fn,sn) = ind.name()
      self._builder.put_name(fn,sn,key,
                             ref[0] if ref != None else None)

      # If the child has his/her own entry, we are done.
      if ref != None: return 

      # (2) BIRT
      birt = ind.birth()
      if birt != None:
        self._builder.put( " " + self._dic["born"] + " " )
        (d,p) = birt.dateplace()
        self._builder.put( date.formatdate(d) )
        self._builder.put( self.formatplace(p) )
      # (3) DEAT
      deat = ind.death()
      if deat != None:
        self._builder.put_dagger()
        (d,p) = deat.dateplace()
        self._builder.put( date.formatdate(d) )
        self._builder.put( self.formatplace(p) )
      # (4) FAMS
      for n in ind.children_tag_records("FAMS"):
         if ind.sex() == "M": spouse = n.wife()
         elif ind.sex() == "F": spouse = n.husband() 
         if spouse == None: continue
         self._builder.put( "g.m. " ) 
         self._builder.put( " ".join(spouse.name()) ) 
         self._builder.put( "; " ) 

   def vitals(self,ind):
      """Narrate the vital record lines: birth, parents and
      death."""
      assert ind.tag() == "INDI"
      # (1) BIRT
      birt = ind.birth()
      if birt != None:
        self._builder.put( self._dic["born"] + " " )
        (d,p) = birt.dateplace()
        self._builder.put( date.formatdate(d) )
        self._builder.put( self.formatplace(p) )
      # (2) parents
      self.parents(ind)
      self._builder.end_period()
      # (3) DEAT
      deat = ind.death()
      if deat != None:
        self._builder.put_dagger()
        (d,p) = deat.dateplace()
        self._builder.put( date.formatdate(d) )
        self._builder.put( self.formatplace(p) )

   def individual(self,ref=None,number=None,ind=None):
      """
      Generate a report on a single individual with the given reference
      ref (either a xref or a refn).  If given, number is the person's
      ID number in a longer report.
      """
      # look up the person
      if ind == None: ind = self.__file.get(ref)
      key = ind.xref()
      if self.__indicontext:
         self.__context = []

      # check if the person has already been included
      ref = self.__history.get(key)
      if ref != None:
          samefile = (ref[1] ==
                      getattr(self._builder,"basename",None))
          if samefile and ref[0] >= number:
              # a same-file forward reference: this is the
              # entry's own turn (history was filled at queue
              # time), so report in full
              return self.new_individual(ind,number)
          # an earlier entry - in this file, or in an earlier
          # file of a shared-history book (#3): cross-reference
          # the original entry (hyperlinked) instead of
          # duplicating the biography
          (fn,sn) = ind.name()
          self._builder.put_phead_repeat(fn,sn,number,ref[0],key)
          return ref[0]
      return self.new_individual(ind,number)

   def new_individual(self,ind,number):
      """
      Generate a report on a single individual object ind, 
      where number is the person's ID number in a longer report.
      This should only be called from :func:`individual`,
      which determines if the individual needs to be reported
      or can simply be cross-referenced.
      """

      (fn,sn) = ind.name()
      self._builder.put_phead(fn,sn,number,ind.xref())

      # We sort all the child nodes for processing
      rec = IndiBins(ind)

      # (1) OBJE ??
      for obj in rec["OBJE"]:
          if not obj.get_use(): continue
          self._builder.put_image(obj)

      # (2) Main name
      self._builder.put_name(fn,sn)
      self._builder.end_sentence()


      # (3) vitals (birth and parents); the death is narrated
      # last among the events below (#6)
      birt = ind.birth()
      if birt != None: self.event( ind, birt )
      self.parents( ind )
      self._builder.end_period()
      self._builder.end_paragraph()

      # (4) biography (events) - the life events sorted by date,
      # then death last, with burial/cremation after it (#6)
      evs = [ Event(e) for e in rec[None]
              if e.tag() not in ("BIRT", "DEAT", "BURI", "CREM") ]
      evs.sort()
      for e in evs:
         self.event( ind, e )
      tail = [ Event(e) for e in rec[None]
               if e.tag() in ("DEAT", "BURI", "CREM") ]
      tail.sort()
      for e in tail:
         self.event( ind, e )
      self._builder.end_period()
      self._builder.end_paragraph()

      # (5) NOTE
      for n in ind.children_tags("NOTE"):
         self._builder.put(n.gettext())
         for s in n.sources(): self.citation(s)
         self._builder.end_paragraph()

      # (6) FAMS
      for n in ind.children_tag_records("FAMS"):
         if ind.sex() == "M": spouse = n.wife()
         elif ind.sex() == "F": spouse = n.husband() 
         else: 
            print("Warning! Unknown gender for individual", ind.xref())
            spouse = n.wife()
            if spouse == ind: spouse = n.husband() 
         short = False
         if spouse != None:
           sref = self.__history.get( spouse.xref() )
           # shorten only for an earlier entry in the same file:
           # a cross-file entry (#3) leaves the children to be
           # narrated here, where the family belongs
           if sref != None \
              and sref[1] == getattr(self._builder,"basename",None) \
              and sref[0] < number: short = True
         self.spouse( n, spouse, short )
         if short: continue
         cc = n.children_count_exact()
         # TODO: Check examples
         # TODO: -> Discuss missing children in records
         cs = list(n.children())
         if cc:
             if len(cs) > cc:
                 print("Warning! Inconsistency.  Too many children recorded.")
             if cc == 0:
               self._builder.put( "Dei hadde ingen born\n" )
               self._builder.end_period()
             elif len(cs) > 0:
               self._builder.put( "Dei hadde " + str(cc) + " born:\n" )
             else:
               self._builder.put( "Dei hadde " + str(cc) + " born" )
               self._builder.end_period()
         if len(cs) > 0:
           if not cc: self._builder.put( "Born:" )
           self._builder.put_enum_s()
           for c in cs:
              self._builder.put_item_s()
              self.child(c)
              self._builder.put_item_e()
           self._builder.put_enum_e()
         self._builder.end_paragraph()

      # (7) other names (with TYPE) (name pieces, ROMN and FONE ignored)
      L = list(ind.children_tags("NAME"))
      if len(L) > 1:
         self._builder.put_subheader( "Ogso kjend som: " )
         for node in L[1:-1]:
            (f,s) = parse_name( node )
            self._builder.put_name( f,s )
            self._builder.put( ", " )
            # TODO print sources
         (f,s) = parse_name( L[-1] )
         self._builder.put_name( f,s )

      # (8) ASSO
      L = list(ind.children_tags("ASSO"))
      if len(L) > 0:
        self._builder.put_subheader( self._dic.get("associates").capitalize() )
        for a in L: self.associate(a)

      # (9) SOUR (with PAGE) (ignore EVEN, QUAY)
      #    NOTE (url only) -> link
      #    NOTE (other) -> footnote
      #    DATA -> deferred -> quotation
      #    OBJE ??
      L = list(ind.children_tags("SOUR"))

      if len(L) > 0:
        self._builder.put_subheader( self._dic.get("sources").capitalize() )
        for cit in L: self.citation(cit)
   def listbio(self,q):
      """Report every individual in the queue with a full
      biography; generation changes break the flow ('Alternativ
      line' marks collateral lines)."""
      lst = -1
      while not q.empty():
         (n, ind ) = q.get(False)
         if n <= lst:
             self._builder.put_shead(title="Alternativ line")
         lst = n
         self.individual( ind=ind, number=n )
   def list(self,q):
      """Report every individual in the queue as a short entry in
      a numbered list."""
      lst = -1
      self._builder.put_enum_s()
      while not q.empty():
         (n, ind ) = q.get(False)
         if n <= lst:
             self._builder.put_enum_e()
             self._builder.put_shead(title="Alternativ line")
             self._builder.put_enum_s(n-1)
         lst = n
         self._builder.put_item_s( )
         self.simplename( ind )
         self._builder.put_item_e( )
      self._builder.put_enum_e()


class Builder(object):
   """
   The abstract Builder of the report generator: a plain-text
   console default for every emitter.  A concrete builder
   (report.tex.texBuilder for LaTeX) overrides the methods it
   needs; the Director (Report) calls only these.
   """
   def put_url(self,url,text=None):
      """Emit an external hyperlink."""
      if text == None: print( f"<URL:{url}>" )
      else: print( f"{text} <URL:{url}>" )
   def put_cite(self,ref,quot=[],fq=[]):
      """Emit a citation, optionally with source quotes."""
      print( "[{ref}]" )
   def put_comment(self,x):
      """Emit a comment (invisible in the final output)."""
      pass
   def put_name(self,fn,sn,key=None,ref=None):
      """Emit a person's name in running text; ref cross-references
      an existing report entry."""
      if ref == None: print("%s %s" % (fn,sn))
      else: print("%s %s (sjå %s)" % (fn,sn,ref) )
   def put_phead(self,fn,sn,no,key):
      """Emit the header of a new person entry (no is the entry
      number, key the xref label)."""
      print("%s\t%s %s" % (no,fn,sn))
      print()
   def put_phead_repeat(self,fn,sn,no,ref,key):
      """Emit a cross-reference header for a person already
      reported under entry ref."""
      print("%s\t%s %s (sjå %s)" % (no,fn,sn,ref))
      print()
   def put_subheader(self,header):
      """Emit a bold run-in sub-header."""
      print(header + ":")
   def put_book_title(self,h):
      """Emit the report title."""
      print(f" ###    {h}    ### " )
   def put_shead(self,title=""):
      """Emit a section heading."""
      print("* " + title + "\n")
   def put_chead(self,title=""):
      """Emit a chapter heading."""
      print("*" + title + "\n")
   def put_image(self,*a):
      """Emit an image (media object)."""
      pass
   def put_item_s(self):
      """Open a list item."""
      print("  + ")
   def put_item_e(self):
      """Close a list item."""
      print()
   def put_enum_s(self,n=0):
      """Open a numbered list, optionally continuing at n."""
      print()
   def put_enum_e(self):
      """Close a numbered list."""
      print()
   def put_quot_s(self):
      """Open a quotation."""
      print("«")
   def put_quot_e(self):
      """Close a quotation."""
      print("»")
   def put_foot_s(self):
      """Open a footnote."""
      print("{")
   def put_foot_e(self):
      """Close a footnote."""
      print("}")
   def put_dagger(self):
      """Emit the death marker at a narration site: the dagger
      (†) in LaTeX.  Called wherever the report narrates a death
      (event listings, child lines, vitals) in place of the
      dictionary word, so that «død» in prose is never rewritten."""
      print("d. ")
   def end_paragraph(self):
      """End the current paragraph."""
      print("\n\n")
   def end_period(self):
      """End the current sentence with a period."""
      print(".  ")
   def end_sentence(self):
      """Join two clauses of one sentence."""
      print(", ")
   def put(self,x):
      """Emit running text."""
      print(x)
   def preamble(self):
      """Emit whatever precedes the report body."""
      pass
   def postamble(self):
      """Emit whatever follows the report body."""
      pass
   def put_bib( self, xref, author, title, url, publication, notes ):
     """Emit one bibliography entry."""
     pass
