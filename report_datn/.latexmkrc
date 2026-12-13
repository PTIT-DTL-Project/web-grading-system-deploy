# Mặc định: chạy `latexmk` trong thư mục này sẽ build BTL.tex bằng pdflatex,
# toàn bộ file trung gian và PDF nằm trong thư mục build/.
@default_files = ('BTL.tex');
$pdf_mode = 1;            # pdflatex (máy không có xelatex)
$out_dir = 'build';
$aux_dir = 'build';
$pdflatex = 'pdflatex -interaction=nonstopmode -file-line-error %O %S';
