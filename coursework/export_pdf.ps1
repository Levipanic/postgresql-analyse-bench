param([Parameter(Mandatory = $true)][string]$Bundle)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $Bundle).Path
$source = Join-Path $root 'Курсовая.docx'
$destination = Join-Path $root 'Курсовая.pdf'
$word = New-Object -ComObject Word.Application
try {
    $word.DisplayAlerts = 0
    $doc = $word.Documents.Open($source, $false, $false)
    try {
        $doc.Repaginate()
        foreach ($toc in $doc.TablesOfContents) {
            $toc.Update()
        }
        $doc.Repaginate()
        foreach ($toc in $doc.TablesOfContents) {
            $toc.UpdatePageNumbers()
        }
        $doc.Save()
        $doc.ExportAsFixedFormat($destination, 17)
        [pscustomobject]@{
            Pdf = $destination
            Pages = $doc.ComputeStatistics(2)
            Contents = $doc.TablesOfContents.Count
        }
    }
    finally {
        $doc.Close(0)
    }
}
finally {
    $word.Quit(0)
}
