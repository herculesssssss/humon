//go:build windows

package logtail

import "os"

func fileInode(_ os.FileInfo) uint64 {
	return 0
}
