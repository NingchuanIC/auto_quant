# AutoQuant research report

This project contains the editable English LaTeX report, vector figures, generated tables, and supplementary research evidence for the eight retrospective price/momentum and volume/liquidity tasks F001–F008.

## Compile

Run this command from this directory with TeX Live or MiKTeX and Perl available.

~~~sh
latexmk -pdf -interaction=nonstopmode -halt-on-error -jobname=AutoQuant_Research_Report main.tex
~~~

A direct pdfLaTeX and BibTeX build also works.

~~~sh
pdflatex -interaction=nonstopmode -halt-on-error -jobname=AutoQuant_Research_Report main.tex
bibtex AutoQuant_Research_Report
pdflatex -interaction=nonstopmode -halt-on-error -jobname=AutoQuant_Research_Report main.tex
pdflatex -interaction=nonstopmode -halt-on-error -jobname=AutoQuant_Research_Report main.tex
~~~

Compilation reads the included vector PDFs and TeX tables. The source uses the standard LaTeX article class, Latin Modern, booktabs, natbib/BibTeX, algorithmicx, hyperref, and cleveref. No course template or author roster was found in the repository; the title page identifies the AutoQuant Project. Edit the title block and PDF metadata in [main.tex](main.tex) to add submission-specific author information.

## Rebuild evidence and figures

Use Python 3.10 or later. Rebuilding tables and figures requires NumPy and Matplotlib. From this directory in the source repository, run the following in order.

~~~sh
python -B scripts/build_evidence.py
python -B scripts/build_tables.py
python -B scripts/build_figures.py
~~~

The evidence script uses the sibling formal experiment archive. It checks all source manifest records and reconciles all 64 selected replay rows with their archived result files. The tables script independently checks 240 archived paired bootstrap intervals and the corresponding means, medians, and counts. The figure script uses receipt values for all empirical plots and writes PDF vectors for both diagrams and plots. These scripts read saved evidence without starting a training, backtest, or model session.

For a standalone rebuild of just the tables and figures, extract all three evidence ZIPs into the same directory, set the environment variable AUTOQUANT_EVIDENCE_ROOT to that directory, and run the two rendering scripts. The included supplementary data and outputs allow the LaTeX project to compile as delivered.

## Evidence map

- [Supplementary index](supplementary/README.md) describes the evidence archives, source manifest, and full-precision data.
- [Frozen configuration and raw experiment index](../final_experiment/README.md) links each task to the already archived native research files.
- [Report verification](supplementary/verification.json) stores the audit totals and portable archive checksums.

Prices, feature calculations, the learning snapshot, and live language-model behavior are properties of the archived experiment environment. An independent re-execution would require the data snapshots and runtime versions identified in the appendix.
