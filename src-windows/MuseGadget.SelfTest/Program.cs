using MuseGadget.Core;

var (ok, lines) = SelfTest.RunAll();
foreach (var line in lines) Console.WriteLine(line);
return ok ? 0 : 1;
