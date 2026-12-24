param([switch]$TestAudio)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech
$culture = [Globalization.CultureInfo]::GetCultureInfo('en-US')
$engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new($culture)
$spec = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot 'wake-phrases.json') | ConvertFrom-Json
$phrases = [Collections.Generic.List[string]]::new()
foreach ($prefix in $spec.wake) { $phrases.Add([string]$prefix) }
foreach ($cmd in $spec.commands.PSObject.Properties.Value) {
  foreach ($phrase in $cmd) {
    $phrases.Add([string]$phrase)
    foreach ($prefix in $spec.wake) { $phrases.Add("$prefix $phrase") }
  }
}
$grammar = [System.Speech.Recognition.GrammarBuilder]::new()
$grammar.Culture = $culture
$grammar.Append([System.Speech.Recognition.Choices]::new($phrases.ToArray()))
$engine.LoadGrammar([System.Speech.Recognition.Grammar]::new($grammar))
try {
  if ($TestAudio) {
    $voice = [System.Speech.Synthesis.SpeechSynthesizer]::new()
    try {
      foreach ($text in @('hey meera', 'hey ether', 'open notepad', 'show numbers', 'stop')) {
        $stream = [IO.MemoryStream]::new()
        try {
          $voice.SetOutputToWaveStream($stream)
          $voice.Speak($text)
          $voice.SetOutputToNull()
          $stream.Position = 0
          $engine.SetInputToWaveStream($stream)
          $r = $engine.Recognize()
          $heard = if ($null -ne $r) { $r.Text } else { '' }
          $conf = if ($null -ne $r) { [Math]::Round($r.Confidence, 3) } else { 0 }
          Write-Output "$text => $heard ($conf)"
          $engine.SetInputToNull()
        } finally {
          $stream.Dispose()
        }
      }
    } finally {
      $voice.Dispose()
    }
    exit 0
  }
  $engine.SetInputToDefaultAudioDevice()
  [Console]::WriteLine('READY')
  while ($true) {
    $r = $engine.Recognize([TimeSpan]::FromSeconds(5))
    if ($null -ne $r -and $r.Confidence -ge 0.76) {
      [Console]::WriteLine('HEARD ' + $r.Text)
    }
  }
} finally {
  $engine.Dispose()
}
