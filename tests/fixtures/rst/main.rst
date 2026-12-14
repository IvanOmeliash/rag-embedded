Main
====

Before include.

.. include:: part.inc
   :start-after: BEGIN-MARKER
   :end-before: END-MARKER

After include.

.. include:: chips/{IDF_TARGET_PATH_NAME}.inc

* list item
  .. include:: nested.inc
