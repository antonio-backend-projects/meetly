#!/usr/bin/env python3
import os, sys
sys.path.append(os.path.dirname(os.path.dirname(__file__)))  # <-- aggiunta

from rag import reindex_all

if __name__ == "__main__":
    n_art, n_chunks = reindex_all()
    print(f"Reindex completato: articoli={n_art}, chunks={n_chunks}")
