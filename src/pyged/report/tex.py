#-*- coding: utf-8 -*-
# $Id$

"""
This module provides the a Builder class for LaTeX output,
designed to work in a Builder pattern with the report generator
from the :mod:`report` module.
"""

import codecs

def bib_escape(x):
   """Escape a BibTeX field value: '&' means 'and' in author names."""
   return x.replace( "&", " and " )
def char_escape(x):
   """Escape LaTeX special characters (& % _ #) and tie sentences
   after periods.  The death dagger is not substituted here: it
   is emitted deliberately via put_dagger() where the report
   narrates a death, so words like «døde» or «dødsannonse» in
   prose ride through verbatim (#5)."""
   return x.replace( "&", "\\&" ).replace( "%", "\\%" ).replace( "_", "\\_" ).replace( "#", "\\#" ).replace( ". ", ".\\ " )
def url_escape(x):
   """Escape # and % for use inside \\href; recurses over lists."""
   if hasattr(x, 'replace' ):
       return x.replace( "#", "\\#" ).replace( "%", "\\%" ) ;
   else:
       return [ url_escape(y) for y in x ]

class texBuilder(object):
   """
   The LaTeX Builder: writes a standalone document (scrartcl with
   the llbook package) plus a companion BibTeX file.  The Director
   is report.report.Report; the abstract contract is
   report.report.Builder.
   """
   llpackage = u"llbook"
   author = u"Hans Georg Schaathun"
   title = ""
   bibstyle = "plain"
   newperiod = True
   newsentence = False
   def __init__(self,file,title="",author=None,graphicspath=None):
      self._sectiontype = "section"
      self._parsefilename(file)
      self.title = title
      if author: self.author = author
      self.graphicspath = graphicspath

   def _parsefilename(self,file):
      f = file.split( "." )
      if len(f) > 1: bf = "".join(f[:-1])
      else: bf = file
      self.file    = codecs.open( file, "w", "UTF-8" )
      self.bibfile = codecs.open( bf + ".bib", "w", "UTF-8" )
      self.basename = bf

   def _write_graphicspath(self):
      """Let \\includegraphics find the media files (the FILE paths
      in the GEDCOM are relative to the media directory)."""
      if self.graphicspath:
         self.file.write( u"\\graphicspath{{%s/}}\n" % (self.graphicspath,) )

   def preamble(self,h=None,preamble=None):
       """Write the document preamble and title page; a custom
       preamble string overrides the default entirely."""
       if preamble: self.file.write( preamble )
       else: self.file.write(
            u"\\documentclass[combine,nynorsk,pdftex,twocolumn,10pt,oneside]{scrartcl}\n"
            + u"\\pagestyle{myheadings}\n\n"
            + u"\\usepackage{" + self.llpackage + "}\n"
            + u"\\xdef\\AncDec{Ancestors}\n\n"
            + u"\\begin{document}\n\n"
            + u"\\author{" + self.author + "}\n"
            + u"\\title{" + h + "}\n"
            + u"\\maketitle\n" )
       self._write_graphicspath()

   def postamble(self,txt=None):
      """
      Write necessary material to complete the report and close
      the files.
      """
      if txt:
         self.file.write( txt )
      else:
         self.file.write( "\\bibliographystyle{%s}\n" % (self.bibstyle,) )
         self.file.write( "\\bibliography{%s}\n" % (self.basename,) )
         self.file.write( "\\end{document}\n" )
      self.file.close()
      self.bibfile.close()
   def put_url(self,url,text="link"):
       """Emit an external hyperlink."""
       url = url_escape(url)
       self.file.write( "\\href{%s}{%s}" % (url,text,) )
   def put_cite(self,ref,page=None,media=[],quot=[],fq=[]): 
      """Emit a \\cite command (key = the source's bare xref),
      optionally with page numbers, source quotes and media links."""
      ms = [ "\\href{" + url_escape(m) + "}{\\textcolor{magenta}{\\ding{253}}}"
             for m in media ]
      if page:
         ps = ", ".join(page)
      else: 
         ps = ""
      s = "".join( ms )
      ref = ref.strip("@")   # BibTeX keys are xrefs without @
      if not ps:
         texstring = " \\cite{%s}" % (ref,)
      elif len(ps) < 20:
         texstring = " \\cite[%s]{%s}" % (ps,ref,) 
      else:
         texstring = " \\footnote{\\cite{%s} %s.}\n" % (ref, ps + " " +s) 
      if ms: texstring += s 
      if quot:
          qs = [ q.value_cont() for q in quot ]
          qs = [ q for q in qs if q[:7] != "http://" ]
          qs = [ q for q in qs if q[:7] != "Http://" ]
          for q in qs:
              self.put_quot_s()
              self.file.write( char_escape(q) )
              self.put_quot_m()
              self.file.write( texstring )
              self.put_quot_e()
      elif fq:
          qs = [ q.value_cont() for q in fq ]
          qs = [ q for q in qs if q[:7] != "http://" ]
          qs = [ q for q in qs if q[:7] != "Http://" ]
          for q in qs:
              self.file.write( u"\\footnote{«%\n" )
              self.file.write( char_escape(q)+u"»\n" )
              self.file.write( texstring + "}" )
      else:
         self.file.write( texstring )
      return
   def put_comment(self,x):
      """Emit a LaTeX comment line."""
      if x == None: return 
      self.file.write( "% " + str(x) + "\n" )
   def put_name(self,fn,sn,key=None,ref=None): 
      """Emit a name in running text (surname in small caps);
      ref cross-references an existing report entry - hyperlinked
      to its label when the key is known, so the reference also
      resolves across the files of a multi-file book (#3)."""
      if ref == None: s = "%s \\textsc{%s}" % (fn,sn,)
      elif key == None:
         s = "%s \\textsc{%s} (\\textsc{%s})" % (fn,sn,ref)
      else:
         s = ("%s \\textsc{%s} (\\hyperref[%s]{\\textsc{%s}})"
              % (fn,sn,key,ref))
      self.file.write( s )
      self.newperiod = False
   def put_phead(self,fn,sn,no,key): 
      """Emit the header of a new person entry."""
      self.file.write( "\\PersonHeader{%s}{%s %s}{%s}\n\n" % (no,fn,sn,key) )
   def put_phead_repeat(self,fn,sn,no,ref,key): 
      """Emit a cross-reference header for an already reported
      person (entry ref): hyperlinked to the entry's label, so it
      resolves also when the entry lives in another file of a
      shared-history book (#3)."""
      self.file.write( "\\PersonRepeat{%s}{%s}{%s %s}{%s}\n\n"
                       % (ref,no,fn,sn,key) )
   def put_subheader(self,header):
      """Emit a bold run-in sub-header."""
      self.file.write( "\\paragraph{%s}\n" % (header,) )
   def put_shead_s(self):
      """Open a starred section heading."""
      self.file.write( "\\" + self._sectiontype + "*{" )
   def put_shead_e(self):
      """Close a starred section heading."""
      self.file.write( "}\n" )
   def put_shead(self,title=""):
      """Emit a complete starred section heading."""
      self.file.write( "\\" + self._sectiontype + "*{" + title + "}\n" )
   def put_chead(self,title=""):
      """Emit a chapter heading."""
      self.file.write( "\\chapter{" + title + "}\n" )
   def put_item_s(self):
      """Open a list item."""
      self.file.write( "  \\item " )
   def put_item_e(self):
      """Close a list item."""
      self.file.write( "\n" )
   def put_enum_s(self,n=None):
      """Open an enumerate environment, optionally continuing the
      numbering at n."""
      self.file.write( "\\begin{enumerate}\n" )
      if not n is None:
         self.file.write( "\\setcounter{enumi}{" + str(n) + "}\n" )
   def put_enum_e(self):
      """Close the enumerate environment."""
      self.file.write( "\\end{enumerate}\n" )
   def put_quot_s(self):
      """Open a quotation and its opening guillemet."""
      self.file.write( u"\\begin{quoting}\n«" )
   def put_quot_m(self):
      """Close the quotation's guillemet (before an in-quote
      citation)."""
      self.file.write( u"»\n" )
   def put_quot_e(self):
      """Close the quotation environment."""
      self.file.write( u"\\end{quoting}\n" )
   def put_foot_s(self):
      """Open a footnote."""
      self.file.write( "\\footnote{" )
   def put_foot_e(self):
      """Close a footnote."""
      self.file.write( "}\n" )
   def put_dagger(self):
      """Emit the death dagger mark, handling the running-text
      joining state (newperiod/newsentence) exactly like put()."""
      if self.newperiod:
         self.newperiod = False
      elif self.newsentence:
         self.newsentence = False
         self.file.write( ", " )
      else:
         self.file.write( " " )
      self.file.write( "$\\dagger$" )
   def end_paragraph(self):
      """End the current paragraph and reset the punctuation
      state."""
      self.file.write( "\n\n" )
      self.newperiod = True
      self.newsentence = False
   def end_sentence(self):
      """Mark that a clause just ended (the next text joins with
      a comma)."""
      self.newsentence = True
   def end_period(self,p="."):
      """Write a sentence period unless the sentence was already
      punctuated (no doubled periods)."""
      if not self.newperiod:
         self.file.write( p + "\n" )
         self.newperiod = True
         self.newsentence = False
   def put(self,x):
      """Emit running text: an embedded http URL becomes a
      hyperlink, and the punctuation state (newperiod,
      newsentence) controls capitalisation and joining."""
      if x == None: return 
      try:
         idx = x.find( u"http://" )
      except:
         print(x)
      if idx >= 0:
          s = char_escape(x[:idx]) 
          if self.newperiod: 
              s = capFirst(s)
              self.newperiod = False
          elif self.newsentence:
              s = ", " + s
          self.file.write( char_escape(x[:idx]) )
          x = x[idx:].split(None,1)
          if len(x) > 1:
             (url,x) = x
             self.put_url(url)
             self.put( x )
          else:
             self.put_url(x)
      else:
          if self.newperiod: 
              x = capFirst(x)
              self.newperiod = False
          elif self.newsentence:
              x = ", " + x
              self.newsentence = False
          else: x = " " + x
          try:
              self.file.write( char_escape(x) )
          except:
              print(x)
   def put_image( self, obj ):
          """Emit an image float for a media object (its title,
          file and label)."""
          t = obj.get_title()
          f = obj.get_file()
          if not t: t = ""
          self.put_imagefloat(t,f,obj.xref())
   def put_imagefloat( self, title, file, label=None ):
      """Emit an image float with caption and label, cross-refered
      as \\imgref{label}."""
      self.file.write( "\\begin{imagefloat}\n" )
      self.file.write( "\\begin{center}\n" )
      self.file.write( "\\includegraphics[width=0.84\\columnwidth]{" + file + "}\n" )
      self.file.write( "\\end{center}\n" )
      self.file.write( "\\caption{" + char_escape( title ) + "}\n" )
      if label: self.file.write( "\\label{" + label + "}\n" )
      self.file.write( "\\end{imagefloat}\n" )
      if label: self.file.write( "\\imgref{" + label + "}" )

   def put_bib( self, source ):
      """Write a source's BibTeX entry to the .bib file."""
      self.bibfile.write( makeBibtex( source ) )
   def put_abstract_s( self ):
      """Open the abstract environment."""
      self.file.write( "\\begin{abstract}\n" )
   def put_abstract_e( self ):
      """Close the abstract environment."""
      self.file.write( "\\end{abstract}\n" )

def makeBibtexMisc( xref, author=None, title=None, url=None, publication=None, notes=None, media=[] ):
      """A BibTeX @misc entry for a source without a _TEX entry;
      the key is the bare xref, matching the \\cite commands."""
      key = xref.strip("@")   # BibTeX keys are xrefs without @
      r = "@misc{" + key + ",\n"
      if author != None:
         r += "  author = {" + bib_escape(author) + "},\n"
      if title != None:
         r += "   title = {{" +  char_escape(title) + "}},\n"
      if publication != None: n = char_escape(publication)
      else: n = ""
      n += "".join( media )
      if n: r += "  note = {" + n + "},\n"
      if url != None:
         r += "     url = {" + url + "},\n"
      # TODO: Handle notes and URL
      r += "}\n"
      return r
def makeBibtex( source ):
    """The BibTeX text for a source: its _TEX entry verbatim, or
    an @misc fallback built from TITL/AUTH/PUBL and media links."""
    bibtex = source.children_single_tag( "_TEX" )
    ms = source.children_tags( "OBJE" )
    ms = filter( lambda x : x, [ x.get_url() for x in ms ] )
    media = [ "\\href{" + url_escape(m) + "}{\\textcolor{magenta}{\\ding{253}}}"
             for m in ms ]
    if bibtex == None:
        author = source.children_single_val( "AUTH" )
        title  = source.children_single_val( "TITL" )
        pub    = source.children_single_val( "PUBL" )
        xref   = source.xref()
        return makeBibtexMisc( xref, author=author, title=title, publication=pub, media=media )
    else:
        return "@" + bibtex.value_cont()

def capFirst(s):
    """Capitalise the first letter of s, leaving the rest alone."""
    if len(s) < 2: return s.capitalize()
    else: return s[0].capitalize() + s[1:]

class texChapterBuilder(texBuilder):
   """
   Builder for LaTeX chapter/section fragments meant for inclusion
   in a parent document: no preamble or bibliography of its own
   (both belong to the parent).
   """
   def __init__(self,file,title="",headertype="chapter",
                author=None,graphicspath=None):
      self._sectiontype = "section"
      self._parsefilename(file)
      self.title = title
      self.headertype = headertype
      if headertype != "chapter": self._sectiontype = "subsection"
      if author: self.author = author
      self.graphicspath = graphicspath
   def preamble(self,h=None):
       """Write the chapter/section heading.  A graphicspath is
       written as a comment hint: \\graphicspath is preamble-only
       and the fragment lands in the parent's document body."""
       if h:
          self.file.write( u"\\" + self.headertype + "{" + h + "}\n")
       if self.graphicspath:
          # \graphicspath is preamble-only; a chapter file ends up in
          # the document body, so leave it as a hint for the parent
          # document's preamble instead of breaking the build
          self.file.write( u"%% \\graphicspath{{%s/}}\n"
                           % (self.graphicspath,) )

   def postamble(self):
      """
      Write necessary material to complete the report and close
      the files.
      """
      self.file.close()
      self.bibfile.close()
