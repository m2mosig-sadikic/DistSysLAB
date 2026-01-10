#!/usr/bin/perl
use strict;
use warnings;

# Usage:
#   MALICIOUS=1 ./run.pl tests/testXX
#
# Spawns multiple `./process <id> <file> <m_mal>` according to the first line of the test file.
# The last <m_mal> processes (highest pids) behave maliciously.

my $file = $ARGV[0] or die "Usage: $0 <testfile>\n";

# Read test file contents through <> (same as your original script)
my @input_lines = <>;
my $num_processes = shift @input_lines;
chomp($num_processes);

# How many malicious processes? (default 0)
my $m_mal = $ENV{"MALICIOUS"} // 0;
$m_mal =~ /^\d+$/ or die "MALICIOUS must be a non-negative integer\n";
$m_mal = int($m_mal);
if ($m_mal > $num_processes) {
    die "MALICIOUS ($m_mal) cannot be > number of processes ($num_processes)\n";
}

# Spawn the processes and wait for them
for (my $i = 0; $i < $num_processes; $i++) {
    my $pid = fork();
    if (!defined $pid) {
        die "Fork failed: $!";
    } elsif ($pid == 0) {
        # Redirect stdout to log$i.txt (this is what the checker reads)
        close STDOUT;
        open(STDOUT, '>', "log$i.txt") or die "Can't redirect stdout: $!";

        # Redirect stderr too, useful for debugging if needed
        close STDERR;
        open(STDERR, '>', "err$i.txt") or die "Can't redirect stderr: $!";

        # Execute the process for a maximum of 2 seconds
        exec("timeout", "2", "./process", $i, $file, $m_mal) or die "Exec failed: $!";
    }
}

1 while wait() >= 0;

for my $l (@input_lines) {
    print "Broadcast $1 to $2 processes\n" if ($l =~ /BCAST (\d+) (\d+)/);
}
print "Malicious processes: $m_mal (highest pids)\n";

# Open log$i.txt and check consistency
my %delivered;
for my $i (0 .. $num_processes - 1) {
    open(my $log_fh, '<', "log$i.txt") or die "Could not open log$i.txt: $!";
    my @log_lines = <$log_fh>;
    close($log_fh);

    for my $l (@log_lines) {
        if ($l =~ /\[Process (\d+)\] DELIVERED (.+)\s*$/) {
            my $msg = $2;
            $delivered{$msg}++;
        }
    }
}

if (keys(%delivered) == 0) {
    die "No messages delivered\n";
}
if (keys(%delivered) != 1) {
    die "Multiple distinct messages delivered: " . join(", ", keys(%delivered)) . "\n";
}

my ($only_msg) = keys %delivered;
if ($delivered{$only_msg} != $num_processes) {
    die "Not all processes delivered the message $only_msg\n";
}

print "All processes delivered the message $only_msg\n";
