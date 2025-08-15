# ArcGIS Online Backup

This script will download feature services from ArcGIS Online as zipped file geodatabases and save them to a local folder. It also has a log of the script run that will be emailed once completed. It also has the option to delete old files. 

# Requirements

- AGO Account with the access to all feature services to be downloaded
- An email server if you want to send emails (Code will need modified depending on your email setup)
- All the python dependencies in the script should be available in the standard Conda env that comes with ArcGIS Pro. Thus if you have ArcGIS Pro, you should be able to just use the python interpreterthat comes with Pro and don't have to install anything else


# Instructions
- Tag all the services you want to backup with a special tag that the script will search for. Also make sure the account the script is logging on as is able to access and download that service (check groups)
- If you choose to use keyring to store the user and password, set that up on the machine that will be running the script
- Change all the user parameters in the script (account, file location, search tag, ect.)
- Once the script seems to be working consistently, best to create a batch file then task schedule to run as often as backups are needed
- Keep in mind, this script will create a fgdb hosted on AGO, download it, then delete the fgdb but it is not a permanent deletion. If recycle bin is enabled for your AGO org then they will be there until cleared by the system, thus this could potentially get large and use more credits
