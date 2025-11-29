#!/usr/bin/perl
use strict;
use warnings;

my $file = $ARGV[0] or die "Usage: $0 <testfile>\n";

# Read first line to get number of processes
open(my $fh, "<", $file) or die "Cannot open file $file\n";
my $num_processes = <$fh>;
chomp($num_processes);
close($fh);

my @children;

for (my $i = 0; $i < $num_processes; $i++) {
    my $pid = fork();
    if (!defined $pid) {
        die "Fork failed: $!";
    }
    elsif ($pid == 0) {
        exec("./process_benchmark", $i, $file) or die "Exec failed: $!";
        exit;
    }
    push @children, $pid;
}

# Wait all children
while (wait() != -1) {}

