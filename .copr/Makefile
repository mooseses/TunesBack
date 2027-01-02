# Fedora's Copr runs this to make the source package (see packaging/linux/copr/srpm.sh).
srpm:
	dnf -y install rpm-build curl
	bash packaging/linux/copr/srpm.sh "$(outdir)"
